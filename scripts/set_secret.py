#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一个 API Key 写进 GitHub 仓库的 Actions Secret（本机手动跑）。

为什么需要：
    Secret 只能加密后写入，网页上填要手点好几步；这个脚本读本机 key 文件，
    用仓库公钥做 sealed box 加密再 PUT，Key 不出现在命令行、不打印、不进聊天。

用法：
    python scripts/set_secret.py --check                     # 只看现有 Secret 名字
    python scripts/set_secret.py                             # 读 .workbuddy/deepseek.key
    python scripts/set_secret.py --name DEEPSEEK_API_KEY --file 路径

凭据走 Git Credential Manager（内存取，不打印、不落盘）。写完建议删掉本地 key 文件。
"""
from __future__ import annotations

import argparse
import base64
import json
import pathlib
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_KEY_FILE = ROOT / ".workbuddy" / "deepseek.key"
OWNER, REPO = "rizzot23", "nba-daily"


def token() -> str:
    p = subprocess.run(["git", "credential", "fill"],
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True, cwd=ROOT)
    for line in p.stdout.splitlines():
        if line.startswith("password="):
            return line[9:].strip()
    raise RuntimeError("没从 Git Credential Manager 取到 GitHub 凭据")


def api(path: str, tok: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"https://api.github.com/repos/{OWNER}/{REPO}{path}", data=data, method=method,
        headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "set-secret/1.0"})
    with urllib.request.urlopen(req, timeout=45) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="DEEPSEEK_API_KEY")
    ap.add_argument("--file", default=str(DEFAULT_KEY_FILE))
    ap.add_argument("--check", action="store_true", help="只列出现有 Secret 名字")
    args = ap.parse_args()

    tok = token()
    if args.check:
        names = [s["name"] for s in api("/actions/secrets", tok).get("secrets", [])]
        print("现有 Secret：", names or "（空）")
        return 0

    kp = pathlib.Path(args.file)
    if not kp.exists():
        print(f"没找到 {kp}。先把 Key 粘进这个文件（只有一行），再跑一次。")
        return 1
    value = kp.read_text(encoding="utf-8").strip()
    if not value or len(value) < 20:
        print(f"{kp} 里不像是一把 Key（长度 {len(value)}），检查一下。")
        return 1

    from nacl import encoding, public
    pk = api("/actions/secrets/public-key", tok)
    sealed = public.SealedBox(
        public.PublicKey(pk["key"].encode(), encoding.Base64Encoder())
    ).encrypt(value.encode())
    api(f"/actions/secrets/{args.name}", tok, "PUT", {
        "encrypted_value": base64.b64encode(sealed).decode(),
        "key_id": pk["key_id"]})

    print(f"已写入 Secret：{args.name}（{len(value)} 字符，值不回显）")
    print(f"本地文件可以删了：{kp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
