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


def download():
    result = subprocess.run(
        ["curl", "-q", "--fail", "--silent", "--show-error", "--proto", "=https",
         "--max-time", "25", "--retry", "2", "--max-filesize", "1048576", UPSTREAM],
        check=True, stdout=subprocess.PIPE,
    )
    return result.stdout.decode("utf-8-sig")


def parse(text, filename, allowed):
    sections = {section: [] for section in SECTIONS}
    current = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            continue
        if current not in allowed:
            raise ValueError(f"{filename}:{number} 不允许在 [{current}] 中写入内容")
        sections[current].append(line)
    return sections


def serialize(sections):
    return "\n\n".join(
        f"[{name}]\n" + "\n".join(sections[name]) for name in SECTIONS if sections[name]
    ) + "\n"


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
        if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
            raise ValueError("规则集需要不含身份信息和查询参数的 HTTPS 地址")
    elif kind not in {"DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "DOMAIN-WILDCARD",
                      "GEOIP", "IP-ASN", "DST-PORT", "USER-AGENT", "URL-REGEX"}:
        raise ValueError(f"不支持的规则类型 {kind}")


def validate_broker():
    kinds = set()
    for number, line in enumerate(BROKER.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        parts = line.split(",")
        if len(parts) == 3 and parts[0] == "IP-CIDR" and parts[2] == "no-resolve":
            ipaddress.IPv4Network(parts[1])
        elif not (len(parts) == 2 and parts[0] in {"DOMAIN", "DOMAIN-SUFFIX"}
                  and re.fullmatch(r"[\w.-]+\.[\w-]+", parts[1])):
            raise ValueError(f"Broker.list:{number} 规则格式错误")
        kinds.add(parts[0])
    if kinds != {"DOMAIN", "DOMAIN-SUFFIX", "IP-CIDR"}:
        raise ValueError("Broker.list 缺少域名或 IP 网段规则")


def merge_rules(upstream, custom, policies):
    rules = list(upstream)
    positions = {}
    for index, line in enumerate(rules):
        validate_rule(line, BUILTINS)
        if line.startswith("RULE-SET,"):
            url = line.split(",")[1]
            if url in positions:
                raise ValueError(f"上游规则集重复 {url}")
            positions[url] = index
    missing = {"AI.list", "Twitter.list", "Global.list", "China.list", "Lan.list"} - {
        url.rsplit("/", 1)[-1] for url in positions
    }
    if missing:
        raise ValueError(f"上游缺少规则集 {', '.join(sorted(missing))}")

    priority = []
    finance = {}
    seen = set()
    for line in custom:
        validate_rule(line, policies)
        if line.startswith("FINAL,"):
            raise ValueError("个人规则不能覆盖 FINAL")
        if not line.startswith("RULE-SET,"):
            priority.append(line)
            continue
        _, url, policy, *_ = line.split(",")
        if url in seen:
            raise ValueError(f"个人规则集重复 {url}")
        seen.add(url)
        filename = url.rsplit("/", 1)[-1]
        if filename in {"Broker.list", "Crypto.txt"}:
            if filename in finance or policy != "💸 股票券商":
                raise ValueError(f"金融规则集重复或代理组错误 {filename}")
            finance[filename] = line
        if url in positions:
            index = positions[url]
            fields = rules[index].split(",")
            fields[2] = policy
            rules[index] = ",".join(fields)
        else:
            priority.append(line)
    if len(finance) != 2:
        raise ValueError("必须同时配置 Broker.list 和 Crypto.txt")
    return priority + rules, [*finance.values(), "FINAL,DIRECT"]


def render(base_text):
    base = parse(base_text, "lazy.conf", {"General", "Rule", "Host", "URL Rewrite", "MITM"})
    if (not base["General"] or base["Rule"][-2:] != ["GEOIP,CN,DIRECT", "FINAL,PROXY"]
            or any(line.startswith("FINAL,") for line in base["Rule"][:-1])):
        raise ValueError("上游配置不完整或兜底策略已变更")
    if base["MITM"] != ["hostname = *.google.cn"]:
        raise ValueError("上游的解密范围发生变化，请先检查 MITM 设置")
    for line in base["URL Rewrite"]:
        if not re.fullmatch(r"\S+\s+https://www\.google\.com/?\s+302", line):
            raise ValueError("上游出现新的重写目标，请先检查 URL Rewrite")
    validate_broker()
    custom = parse(CUSTOM.read_text(encoding="utf-8-sig"), CUSTOM.name,
                   {"General", "Proxy Group", "Host", "Rule"})
    policies = validate_groups(custom["Proxy Group"])
    default = base.copy()
    for section in ("General", "Host"):
        default[section] = list((settings(base[section]) | settings(custom[section])).values())
    default["Proxy Group"] = custom["Proxy Group"]
    default["Rule"], financial_rules = merge_rules(base["Rule"], custom["Rule"], policies)
    company = default.copy()
    company["Rule"] = financial_rules
    general = settings(default["General"])
    general["dns-direct-fallback-proxy"] = "dns-direct-fallback-proxy = false"
    company["General"] = list(general.values())
    return {
        DIST / "default.conf": serialize(default).encode("utf-8"),
        DIST / "company.conf": serialize(company).encode("utf-8"),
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
        print("default.conf、company.conf 和 Broker.list 校验通过")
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
