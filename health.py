import hashlib
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from build import RAW, REPO, UPSTREAM


WORKFLOW = "actions/workflows/update.yml"
ARTIFACTS = ("dist/default.conf", "dist/company.conf", "dist/Broker.list")


def get(url):
    if urlsplit(url).netloc != "raw.githubusercontent.com" or not url.startswith("https://"):
        raise ValueError("仅检查公开的 GitHub Raw 文件")
    return subprocess.check_output(
        ["curl", "-q", "-fsS", "--proto", "=https", "--max-time", "15",
         "--max-filesize", "16777216", url], stderr=subprocess.PIPE,
    )


def api(path):
    endpoint = f"repos/{REPO}/{path}"
    if shutil.which("gh"):
        command = ["gh", "api", "--hostname", "github.com", endpoint]
    else:
        command = ["curl", "-q", "-fsS", "--max-time", "15", f"https://api.github.com/{endpoint}"]
    response = subprocess.check_output(command, stderr=subprocess.PIPE, timeout=25)
    return json.loads(response)


def workflow_issues(workflow, runs, now):
    issues = []
    if workflow["state"] != "active":
        issues.append(f"更新工作流状态为 {workflow['state']}")
    if runs and runs[0]["conclusion"] != "success":
        issues.append(f"最近一次构建为 {runs[0]['conclusion']}，运行编号 {runs[0]['id']}")
    last = next((run for run in runs if run["conclusion"] == "success"), None)
    if not last:
        issues.append("没有查到近期成功构建")
    else:
        started = datetime.fromisoformat(last["run_started_at"].replace("Z", "+00:00"))
        if now - started > timedelta(hours=48):
            issues.append(f"超过 48 小时未成功构建，上次成功运行开始于 {started.isoformat()}")
    return issues


def check_file(url, expected=None):
    for delay in (0, 3, 12):
        if delay:
            time.sleep(delay)
        try:
            data = get(url)
            if expected:
                algorithm = "sha256" if len(expected) == 64 else "sha1"
                digest = hashlib.new(algorithm, f"blob {len(data)}\0".encode() + data).hexdigest()
                if digest != expected:
                    raise ValueError("与 main 内容不一致")
            elif not data.strip() or data.lstrip().startswith(b"<"):
                raise ValueError("空响应或返回了网页")
            if url == UPSTREAM and (b"[Rule]" not in data or b"FINAL,PROXY" not in data):
                raise ValueError("上游配置不完整")
            if not expected and not url.startswith(RAW) and url != UPSTREAM:
                if not any(b"," in line for line in data.splitlines()
                           if line.strip() and not line.lstrip().startswith((b"#", b";", b"//"))):
                    raise ValueError("未找到可用的远程规则行")
            return data, None
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            detail = error.stderr.decode(errors="replace").strip() if isinstance(
                error, subprocess.CalledProcessError
            ) else str(error)
    return None, f"{url} 下载或比对失败，已重试两次。{detail}"


def check():
    issues = []
    hashes = {}
    try:
        workflow = api(WORKFLOW)
        runs = api(WORKFLOW + "/runs?branch=main&status=completed&per_page=30")["workflow_runs"]
        issues.extend(workflow_issues(workflow, runs, datetime.now(timezone.utc)))
        entries = api("git/trees/main?recursive=1")["tree"]
        hashes = {entry["path"]: entry["sha"] for entry in entries}
        if any(name not in hashes for name in (*ARTIFACTS, "Broker.list")):
            issues.append("main 缺少订阅文件或券商源文件")
        elif hashes["Broker.list"] != hashes["dist/Broker.list"]:
            issues.append("券商源文件与发布版不同，请核对最近一次发布")
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as error:
        issues.append(f"无法核实 GitHub 工作流或提交，请检查 API 权限和限流（{type(error).__name__}）")

    dependencies = {UPSTREAM}
    with ThreadPoolExecutor(max_workers=6) as pool:
        pending = {name: pool.submit(check_file, RAW + name, hashes.get(name)) for name in ARTIFACTS}
        for name, future in pending.items():
            data, error = future.result()
            if error:
                issues.append(error)
            elif name.endswith(".conf"):
                try:
                    lines = data.decode("utf-8-sig").splitlines()
                except UnicodeDecodeError:
                    issues.append(f"{name} 不是 UTF-8 配置")
                    continue
                if "[Rule]" not in lines or "[Proxy Group]" not in lines:
                    issues.append(f"{name} 缺失规则或分组")
                if not any(line.startswith(f"RULE-SET,{RAW}dist/Broker.list,") for line in lines):
                    issues.append(f"{name} 未使用发布版券商规则")
                for line in lines:
                    if line.startswith(("RULE-SET,", "DOMAIN-SET,")):
                        dependencies.add(line.split(",")[1].strip())
        dependencies.discard(RAW + "dist/Broker.list")
        for _, error in pool.map(check_file, sorted(dependencies)):
            if error:
                issues.append(error)
    print(f"检查了 {len(ARTIFACTS)} 个发布地址及 {len(dependencies)} 个外部地址（含上游）")
    return issues


if __name__ == "__main__":
    problems = check()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        raise SystemExit(1)
    print("工作流、订阅和规则来源正常")
