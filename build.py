import argparse
import ipaddress
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
BASE = ROOT / ".cache" / "lazy.conf"
CUSTOM = ROOT / "custom.conf"
BROKER = ROOT / "Broker.list"
DIST = ROOT / "dist"
UPSTREAM = "https://raw.githubusercontent.com/LOWERTOP/Shadowrocket/main/lazy.conf"
SECTIONS = ("General", "Proxy Group", "Rule", "Host", "URL Rewrite", "MITM")
BUILTINS = {"DIRECT", "PROXY", "REJECT"}
REPO = "JaxonHu1024/my_proxy"
RAW = f"https://raw.githubusercontent.com/{REPO}/main/"
LEGACY_GOOGLE_PATTERNS = {"^https?://(www.)?g.cn", "^https?://(www.)?google.cn"}


def download():
    result = subprocess.run(
        ["curl", "-q", "--fail", "--silent", "--show-error", "--proto", "=https",
         "--max-time", "25", "--retry", "2", "--max-filesize", "1048576", UPSTREAM],
        check=True, stdout=subprocess.PIPE,
    )
    return result.stdout.decode("utf-8-sig")


def comment_key(section, line):
    if section == "Rule" and "," in line:
        return section, rule_key(line.split(","))
    if section == "URL Rewrite":
        return section, line.split()[0]
    return section, line.partition("=")[0].strip().casefold()


def parse(text, filename, allowed, comments=None):
    sections = {section: [] for section in SECTIONS}
    current = None
    pending = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if comments is not None and current and line.startswith("# "):
            pending.append(line)
        if not line or line.startswith(("#", ";", "//")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            pending = []
            continue
        if current not in allowed:
            raise ValueError(f"{filename}:{number} 不允许在 [{current}] 中写入内容")
        if current == "Rule":
            line = ",".join(part.strip() for part in line.split(","))
        if pending:
            comments[comment_key(current, line)] = pending
            pending = []
        sections[current].append(line)
    return sections


def serialize(sections, title, comments):
    output = [f"# my_proxy · {title}", "# 自动生成。请在 custom.conf 和 Broker.list 中维护规则。"]
    for section in SECTIONS:
        if not sections[section]:
            continue
        output.extend(("", f"[{section}]"))
        previous_policy = None
        for line in sections[section]:
            notes = comments.get(comment_key(section, line))
            if section == "Rule":
                policy = line.split(",")[2] if line.startswith(("RULE-SET,", "DOMAIN-SET,")) else None
                if not notes and policy in {"PROXY", "DIRECT"} and policy != previous_policy:
                    notes = [f"# 通用规则 · {policy}"]
                previous_policy = policy
            if notes:
                if output[-1] != f"[{section}]":
                    output.append("")
                output.extend(notes)
            output.append(line)
    return "\n".join(output) + "\n"


def settings(lines):
    result = {}
    for line in lines:
        name, separator, value = line.partition("=")
        key = name.strip().casefold()
        if not separator or not key or not value.strip() or key in result:
            raise ValueError(f"配置项重复或格式错误 {key}")
        if key in {"include", "update-url", "ca-p12", "ca-passphrase", "private-key"}:
            raise ValueError(f"禁止写入外部配置或证书字段 {key}")
        result[key] = line
    return result


def validate_groups(lines):
    settings(lines)
    groups = {}
    for line in lines:
        name, definition = map(str.strip, line.split("=", 1))
        kind, *parts = (item.strip() for item in definition.split(","))
        if name in BUILTINS or kind not in {"select", "fallback", "url-test", "load-balance", "random"}:
            raise ValueError(f"代理组名称或类型错误 {name}")
        members = [item for item in parts if "=" not in item]
        options = dict(item.split("=", 1) for item in parts if "=" in item)
        pattern = options.get("policy-regex-filter")
        if pattern:
            re.compile(pattern)
        if not pattern and (not members or "" in members):
            raise ValueError(f"代理组没有可选项 {name}")
        if "policy-select-name" in options and options["policy-select-name"] not in members:
            raise ValueError(f"代理组的默认选择不存在 {name}")
        groups[name] = (kind, members)

    def visit(name, ancestors):
        if name in ancestors:
            raise ValueError(f"代理组循环引用 {name}")
        kind, members = groups[name]
        for member in members:
            if member in groups:
                visit(member, ancestors | {name})
            elif kind == "select" and member not in BUILTINS:
                raise ValueError(f"{name} 引用了未知分组 {member}")

    for name in groups:
        visit(name, set())
    return BUILTINS | groups.keys()


def validate_rule(line, policies):
    parts = [part.strip() for part in line.split(",")]
    if parts[-1] == "no-resolve":
        parts.pop()
    if not parts or not all(parts) or parts[-1] not in policies:
        raise ValueError("规则有空字段或引用了未定义的策略")
    kind = parts[0]
    if kind == "FINAL":
        if len(parts) != 2:
            raise ValueError("FINAL 格式错误")
        return
    if len(parts) != 3:
        raise ValueError(f"规则字段数量错误 {kind}")
    match = parts[1]
    if kind in {"IP-CIDR", "IP-CIDR6"}:
        ipaddress.ip_network(match)
    elif kind in {"RULE-SET", "DOMAIN-SET"}:
        url = urlsplit(match)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.port == 0 or url.query or url.fragment or not url.path.rsplit("/", 1)[-1]):
            raise ValueError("规则集需要不含身份信息和查询参数的 HTTPS 地址")
    elif kind not in {"DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "DOMAIN-WILDCARD",
                      "GEOIP", "IP-ASN", "DST-PORT", "USER-AGENT", "URL-REGEX"}:
        raise ValueError(f"不支持的规则类型 {kind}")


def rule_key(fields):
    kind, match = fields[:2]
    if kind == "FINAL":
        return (kind,)
    if kind in {"RULE-SET", "DOMAIN-SET"}:
        url = urlsplit(match)
        parts = url.path.strip("/").split("/")
        if url.netloc.lower() == "raw.githubusercontent.com" and len(parts) >= 4:
            owner, repo = parts[:2]
            return kind, owner.casefold(), repo.casefold(), parts[-1]
    if kind.startswith("DOMAIN") and kind != "DOMAIN-SET":
        match = match.casefold()
    return kind, match


def indexed_rules(lines, policies, source):
    result = {}
    for line in lines:
        validate_rule(line, policies)
        fields = line.split(",")
        key = rule_key(fields)
        if key in result:
            raise ValueError(f"{source} 中有重复或无法区分的规则 {key}")
        result[key] = fields
    return result


def merge_rules(upstream, custom, policies):
    base = indexed_rules(upstream, policies, "lazy.conf")
    personal = indexed_rules(custom, policies, "custom.conf")
    names = {key[-1] for key in base if key[0] == "RULE-SET"}
    missing = {"AI.list", "Twitter.list", "Facebook.list", "Global.list", "China.list", "Lan.list"} - names
    if missing:
        raise ValueError(f"上游缺少规则集 {', '.join(sorted(missing))}")

    upstream_final = base.pop(("FINAL",))
    custom_final = personal.pop(("FINAL",), None)
    finance = {}
    for key, fields in personal.items():
        original = base.pop(key, None)
        if fields[0] in {"RULE-SET", "DOMAIN-SET"} and original and fields[1] != RAW + "dist/Broker.list":
            fields[1] = original[1]
        if fields[0] != "RULE-SET":
            continue
        filename = fields[1].rsplit("/", 1)[-1]
        if filename in {"Broker.list", "Crypto.txt"}:
            if filename in finance or fields[2] in BUILTINS:
                raise ValueError(f"金融规则集重复或未指定代理组 {filename}")
            if filename == "Broker.list" and fields[1] != RAW + "dist/Broker.list":
                raise ValueError("券商规则必须引用发布版 dist/Broker.list")
            finance[filename] = fields
    if len(finance) != 2 or len({fields[2] for fields in finance.values()}) != 1:
        raise ValueError("Broker.list 和 Crypto.txt 必须引用同一金融代理组")
    daily = [",".join(fields) for fields in (*personal.values(), *base.values(), custom_final or upstream_final)]
    company = [",".join(fields) for fields in (*finance.values(), custom_final or ("FINAL", "DIRECT"))]
    return daily, company


def rewrites(lines):
    result = {}
    for line in lines:
        parts = line.split()
        if len(parts) < 2 or parts[0] in result:
            raise ValueError("重写规则格式错误或重复")
        result[parts[0]] = line
    return result


def render(base_text):
    base = parse(base_text, "lazy.conf", SECTIONS)
    if not base["General"] or base["Rule"][-2:] != ["GEOIP,CN,DIRECT", "FINAL,PROXY"]:
        raise ValueError("上游配置不完整或兜底策略已变更")
    if base["MITM"] != ["hostname = *.google.cn"]:
        raise ValueError("上游的解密范围发生变化，请先检查 MITM 设置")
    for line in base["URL Rewrite"]:
        if not re.fullmatch(r"\S+\s+https://www\.google\.com/?\s+302", line):
            raise ValueError("上游出现新的重写目标，请先检查 URL Rewrite")
    comments = {
        ("General", "skip-proxy"): ["# 系统代理例外与隧道排除路由"],
        ("General", "ipv6"): ["# IPv6 支持与地址选择"],
        ("General", "udp-policy-not-supported-behaviour"): ["# UDP、STUN 与 QUIC"],
        ("Rule", ("FINAL",)): ["# 未命中以上规则的请求"],
        ("MITM", "hostname"): ["# 仅列出解密范围，证书和私钥由设备管理。"],
    }
    custom = parse(CUSTOM.read_text(encoding="utf-8-sig"), CUSTOM.name, SECTIONS, comments)
    general = settings(base["General"]) | settings(custom["General"])
    excluded = "tun-excluded-routes"
    if excluded in general:
        routes = [route.strip() for route in general[excluded].partition("=")[2].split(",")]
        omit = {"", "127.0.0.0/8"}
        if "224.0.0.0/4" in routes:
            omit.add("239.255.255.250/32")
        kept = [route for route in routes if route not in omit]
        if kept:
            general[excluded] = f"{excluded} = {', '.join(kept)}"
        else:
            del general[excluded]
    default = {"General": list(general.values())}
    for section in ("Host", "Proxy Group", "MITM"):
        default[section] = list((settings(base[section]) | settings(custom[section])).values())
    if settings(default["MITM"]).keys() - {"hostname"}:
        raise ValueError("MITM 仅允许 hostname，证书留在设备端")
    rewrite = rewrites(custom["URL Rewrite"])
    for pattern, line in rewrites(base["URL Rewrite"]).items():
        if pattern not in LEGACY_GOOGLE_PATTERNS:
            rewrite.setdefault(pattern, line)
    default["URL Rewrite"] = list(rewrite.values())
    policies = validate_groups(default["Proxy Group"])
    default["Rule"], financial_rules = merge_rules(base["Rule"], custom["Rule"], policies)
    company = default.copy()
    company["Rule"] = financial_rules
    general["dns-direct-fallback-proxy"] = "dns-direct-fallback-proxy = false"
    company["General"] = list(general.values())
    return {
        DIST / "default.conf": serialize(default, "日常模式 · 按服务分流", comments).encode("utf-8"),
        DIST / "company.conf": serialize(company, "公司模式 · 金融服务单独分流", comments).encode("utf-8"),
        DIST / BROKER.name: BROKER.read_bytes(),
    }


def save(files):
    pending = {}
    try:
        for path, data in files.items():
            if path.exists() and path.read_bytes() == data:
                continue
            path.parent.mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".tmp-", delete=False) as temp:
                pending[path] = Path(temp.name)
                temp.write(data)
        for path, staged in pending.items():
            os.replace(staged, path)
            print(f"已更新 {path.relative_to(ROOT)}", flush=True)
    finally:
        for staged in pending.values():
            staged.unlink(missing_ok=True)


def build(sync=False, check=False):
    fetch = sync or not BASE.exists()
    text = download() if fetch else BASE.read_text(encoding="utf-8-sig")
    files = render(text)
    if check:
        for path, data in files.items():
            if not path.is_file() or path.read_bytes() != data:
                raise ValueError(f"{path.name} 与源文件不一致，请运行 python3 build.py")
        print("两份配置均与构建结果一致，dist/Broker.list 与源文件逐字节相同")
        return
    if fetch:
        files[BASE] = text.encode("utf-8")
    save(files)


def main():
    parser = argparse.ArgumentParser(description="生成日常和公司两份分流配置")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sync", action="store_true", help="拉取上游，合并校验通过后更新本地快照和成品")
    mode.add_argument("--check", action="store_true", help="校验两份成品，不写入文件")
    mode.add_argument("--watch", action="store_true", help="前台监听本地源文件变化")
    args = parser.parse_args()
    last_error = None
    while True:
        try:
            build(sync=args.sync, check=args.check)
            last_error = None
        except (OSError, ValueError, re.error, subprocess.CalledProcessError) as error:
            if not args.watch:
                raise SystemExit(str(error)) from error
            if str(error) != last_error:
                print(error, file=sys.stderr)
                last_error = str(error)
        if not args.watch:
            return
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
