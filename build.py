import argparse
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
BASE = SRC / "base.conf"
OUTPUT = ROOT / "dist" / "default.conf"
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


def read_part(filename, *allowed):
    return parse((SRC / filename).read_text(encoding="utf-8-sig"), filename, allowed)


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
        groups[name] = members

    def visit(name, ancestors):
        if name in ancestors:
            raise ValueError(f"代理组循环引用 {name}")
        for member in groups[name]:
            if member in groups:
                visit(member, ancestors | {name})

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


def apply_policies(rules, policies):
    overrides = json.loads((SRC / "policies.json").read_text(encoding="utf-8"))
    if not isinstance(overrides, dict) or any(
        not isinstance(value, str) or value not in policies for value in overrides.values()
    ):
        raise ValueError("policies.json 中存在未定义的策略或格式错误")
    matches = set()
    result = []
    for line in rules:
        validate_rule(line, BUILTINS)
        if line.startswith("RULE-SET,"):
            fields = line.split(",")
            filename = urlsplit(fields[1]).path.rsplit("/", 1)[-1]
            if filename in overrides and filename in matches:
                raise ValueError(f"基础配置中存在多个同名规则集 {filename}")
            matches.add(filename)
            if filename in overrides:
                fields[2] = overrides[filename]
                line = ",".join(fields)
        result.append(line)
    missing = (overrides.keys() | {"Global.list", "China.list", "Lan.list"}) - matches
    if missing:
        raise ValueError(f"上游缺少规则集 {', '.join(sorted(missing))}")
    return result


def render(base_text):
    base = parse(base_text, "lazy.conf", {"General", "Rule", "Host", "URL Rewrite", "MITM"})
    if not base["General"] or base["Rule"][-2:] != ["GEOIP,CN,DIRECT", "FINAL,PROXY"]:
        raise ValueError("上游配置不完整或兜底策略已变更")
    if base["MITM"] != ["hostname = *.google.cn"]:
        raise ValueError("上游的解密范围发生变化，请先检查 MITM 设置")
    for line in base["URL Rewrite"]:
        if not re.fullmatch(r"\S+\s+https://www\.google\.com/?\s+302", line):
            raise ValueError("上游出现新的重写目标，请先检查 URL Rewrite")
    dns = read_part("dns.conf", "General", "Host")
    groups = read_part("groups.conf", "Proxy Group")["Proxy Group"]
    special = read_part("special.conf", "Rule")["Rule"]
    personal = read_part("personal.conf", "Rule")["Rule"]
    policies = validate_groups(groups)
    output = base.copy()
    for section in ("General", "Host"):
        output[section] = list((settings(base[section]) | settings(dns[section])).values())
    output["Proxy Group"] = groups
    rules = special + personal + apply_policies(base["Rule"], policies)
    for line in rules[:-1]:
        if line.startswith("FINAL,"):
            raise ValueError("只能在规则末尾保留一条 FINAL")
        validate_rule(line, policies)
    output["Rule"] = rules
    return serialize(base), serialize(output)


def replace_if_changed(path, content):
    data = content.encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".tmp-", delete=False)
    try:
        with temporary:
            temporary.write(data)
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    return True


def build(sync=False, check=False):
    text = download() if sync else BASE.read_text(encoding="utf-8-sig")
    snapshot, config = render(text)
    if check:
        if not OUTPUT.exists() or OUTPUT.read_bytes() != config.encode("utf-8"):
            raise ValueError("dist/default.conf 与源文件不一致，请运行 python3 build.py")
        print("配置校验通过")
        return
    if sync and replace_if_changed(BASE, snapshot):
        print("已更新 src/base.conf")
    if replace_if_changed(OUTPUT, config):
        print("已生成 dist/default.conf", flush=True)


def main():
    parser = argparse.ArgumentParser(description="生成手机使用的单文件分流配置")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sync", action="store_true", help="拉取上游，合并校验通过后更新本地快照和成品")
    mode.add_argument("--check", action="store_true", help="离线检查成品与源文件是否一致")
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
