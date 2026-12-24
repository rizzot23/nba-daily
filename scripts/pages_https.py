#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub Pages 自定义域 / HTTPS 证书维护（本机手动跑）

用途：证书长期不签发时，按官方排障口径「删掉自定义域再存回去」，
      逼 GitHub 重新走一遍域验证与证书签发。

用法：
    python scripts/pages_https.py            # 只看当前状态
    python scripts/pages_https.py --drop     # 删除自定义域（cname: null）
    python scripts/pages_https.py --restore  # 把自定义域存回去（触发重新签发）

凭据取自 git credential（Git Credential Manager），只在内存里用，不打印、不落盘。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = None  # set in main
DOMAIN = "nba.20120122.xyz"


def repo_of(root: str) -> tuple[str, str]:
    out = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root,
                         capture_output=True, text=True).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", out)
    if not m:
        raise SystemExit("origin 不是 GitHub 仓库：" + out)
    return m.group(1), m.group(2)


def token_of(root: str) -> str:
    p = subprocess.run(["git", "credential", "fill"], cwd=root,
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    tok = dict(l.split("=", 1) for l in p.stdout.strip().splitlines()
               if "=" in l).get("password", "")
    if not tok:
        raise SystemExit("读不到 github.com 凭据。先在 git 里登录一次（Git Credential Manager）。")
    return tok


def api(url: str, tok: str, method: str = "GET", payload=None):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        method=method,
        headers={"Authorization": "Bearer " + tok,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "yqbl-pages-https",
                 **({"Content-Type": "application/json"} if payload is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        print(f"HTTP {e.code} {method} {url}\n{body}", file=sys.stderr)
        raise


def show(cfg: dict) -> None:
    cert = cfg.get("https_certificate")
    print("cname           :", cfg.get("cname"))
    print("custom_404      :", cfg.get("custom_404"))
    print("build_type      :", cfg.get("build_type"))
    print("source          :", cfg.get("source"))
    print("https_enforced  :", cfg.get("https_enforced"))
    if cert:
        print("certificate     : state=%s  expires=%s  domains=%s  approve=%s"
              % (cert.get("state"), cert.get("expires_at"),
                 cert.get("domains"), cert.get("approver")))
    else:
        print("certificate     : 尚未签发（null）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--drop", action="store_true", help="删除自定义域")
    ap.add_argument("--restore", action="store_true", help="重新写入自定义域")
    args = ap.parse_args()

    root = str(__import__("pathlib").Path(__file__).resolve().parent.parent)
    owner, repo = repo_of(root)
    tok = token_of(root)
    base = f"https://api.github.com/repos/{owner}/{repo}/pages"
    print(f"仓库：{owner}/{repo}\n")

    cfg = api(base, tok)
    print("【当前】")
    show(cfg)
    print()

    # 只带 build_type / source / cname 三项。带上 https_enforced 会被服务端当 404 拒掉
    # （实测 2026-12-02），而 cname 才是这里要动的字段。
    payload = {"build_type": cfg.get("build_type") or "legacy",
               "source": cfg.get("source") or {"branch": "main", "path": "/docs"}}

    if args.drop:
        body = dict(payload, cname=None)
        print("【删除自定义域】PUT cname=null …")
        cfg = api(base, tok, "PUT", body)
        show(cfg)
    elif args.restore:
        body = dict(payload, cname=DOMAIN)
        print(f"【写回自定义域】PUT cname={DOMAIN} …")
        cfg = api(base, tok, "PUT", body)
        show(cfg)
    else:
        return 0

    print()
    print("【操作后】")
    show(api(base, tok))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
