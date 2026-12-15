#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一球不落 · 本机手动触发云端某条 workflow（不依赖网页按钮）

起因（2026-12-10）：用户发现 Actions 页面的「Run workflow」按钮点不动
（服务端其实是好的 —— 用接口 POST 一次就 204，运行也真的起来了），
但手机上没法绕，所以给本机留一条命令：

    python scripts/remote_run.py watchdog   # 补漏：缺哪篇补哪篇
    python scripts/remote_run.py digest     # ESPN 文摘（今天已出会秒退）
    python scripts/remote_run.py english    # 每日篮球英语（今天已出会秒退）
    python scripts/remote_run.py ncaa       # 留洋周报（周三/周六）
    python scripts/remote_run.py report [2026-12-08]   # 战报，可指定比赛日
    python scripts/remote_run.py visit [2026-12-15] [test]  # 访问日报（test=只发测试邮件）

做三件事：读 git 凭据（只在内存里，不打印）→ 触发 → 轮询到结束并打印各步骤结论。
"""
from __future__ import annotations

import datetime
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]

WF = {
    "watchdog": "daily-watchdog.yml",
    "digest": "espn-digest.yml",
    "english": "english-auto.yml",
    "ncaa": "ncaa-auto.yml",
    "report": "daily-report.yml",
    "visit": "visit-report.yml",
}


def repo_of() -> tuple[str, str]:
    out = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT,
                         capture_output=True, text=True).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", out)
    if not m:
        raise SystemExit("origin 不是 GitHub 仓库：" + out)
    return m.group(1), m.group(2)


def token_of() -> str:
    p = subprocess.run(["git", "credential", "fill"], cwd=ROOT,
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    tok = dict(l.split("=", 1) for l in p.stdout.strip().splitlines()
               if "=" in l).get("password", "")
    if not tok:
        raise SystemExit("读不到 github.com 凭据。请先在 git 里登录一次（Git Credential Manager）。")
    return tok


def api(owner: str, repo: str, tok: str, path: str, method: str = "GET",
        payload: dict | None = None):
    url = f"https://api.github.com/repos/{owner}/{repo}{path}"
    headers = {"Authorization": "Bearer " + tok,
               "Accept": "application/vnd.github+json",
               "User-Agent": "yqbl-run"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return r.status, (json.loads(raw) if raw else {})


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in WF:
        print(__doc__)
        print("可用的键：" + " / ".join(WF))
        return 2
    key = sys.argv[1]
    wf = WF[key]
    inputs: dict = {}
    if key == "report" and len(sys.argv) > 2:
        inputs["game_date"] = sys.argv[2].strip()
    if key == "visit":
        if len(sys.argv) > 2 and sys.argv[2].strip():
            inputs["date"] = sys.argv[2].strip()
        if len(sys.argv) > 3 and sys.argv[3].strip().lower() in ("test", "1", "true"):
            inputs["test"] = "true"

    owner, repo = repo_of()
    tok = token_of()
    before = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=5)

    _, wfs = api(owner, repo, tok, "/actions/workflows")
    name = next((w["name"] for w in wfs.get("workflows", []) if w["path"].endswith(wf)), wf)
    print(f"仓库：{owner}/{repo}｜触发：{name}")
    api(owner, repo, tok, f"/actions/workflows/{wf}/dispatches", "POST",
        {"ref": "main", "inputs": inputs})
    print("已触发，等待完成（通常 1~3 分钟）…\n")

    run = None
    for _ in range(90):
        _, data = api(owner, repo, tok, f"/actions/workflows/{wf}/runs?per_page=5")
        for r in data.get("workflow_runs", []):
            created = datetime.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
            if r["event"] == "workflow_dispatch" and created >= before:
                run = r
                break
        if run and run["status"] == "completed":
            break
        time.sleep(5)

    if not run:
        print("没找到这次运行记录，去 Actions 页面看一眼。")
        return 1
    print(f"运行 {run['id']}：{run['conclusion']}")
    _, jobs = api(owner, repo, tok, f"/actions/runs/{run['id']}/jobs")
    for j in jobs.get("jobs", []):
        for s in j.get("steps", []):
            if s.get("conclusion") not in ("skipped", None):
                print(f"  {s['name'][:34]:<34}{s['conclusion']}")
    print(f"\n详情：https://github.com/{owner}/{repo}/actions/runs/{run['id']}")
    return 0 if run["conclusion"] == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
