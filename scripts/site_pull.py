#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把线上仓库（GitHub main）的 docs/ 与 samples/ 同步到本地。

为什么需要它：云端每天自己出稿、自己 commit，本地不一定跟着动。补跑或手动
改东西之前，如果本地基线比线上旧，一 push 就会把云端这几期覆盖掉（历史上
--offline 重建丢过一期，就是这么丢的）。

规则：
  · 只同步 docs/ 和 samples/ 两个目录；scripts/ 一律不碰（本地是开发源）。
  · 只写入、不删除：本地多出来的文件会列出来，但不自动删（可能是你刚生成的）。
  · 默认只报告差异，不动文件；加 --apply 才写入。
  · 加 --tag 会在写入前，先给线上当前 HEAD 打一个备份 tag（backup-年月日-时分），
    万一同步或补跑出问题，一条命令就能回到这个点。

用法：
  python scripts/site_pull.py                 # 看差异
  python scripts/site_pull.py --apply         # 同步到本地
  python scripts/site_pull.py --apply --tag   # 先备份再同步（补跑前建议这样）
  python scripts/site_pull.py --tag-only      # 只打备份 tag
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = "https://api.github.com/repos/rizzot23/nba-daily"
RAW = "https://raw.githubusercontent.com/rizzot23/nba-daily/main/"
SYNC_DIRS = ("docs/", "samples/")
STATE = ROOT / ".workbuddy" / "remote_sync.json"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def token() -> str:
    p = subprocess.run(["git", "credential", "fill"],
                       input="protocol=https\nhost=github.com\n\n",
                       capture_output=True, text=True)
    for line in p.stdout.splitlines():
        if line.startswith("password="):
            return line[9:].strip()
    raise RuntimeError("取不到 GitHub 凭据（git credential fill 为空）")


def api(path: str, tok: str, method: str = "GET", body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": f"Bearer {tok}",
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "site-pull/1.0"})
    with urllib.request.urlopen(req, timeout=45) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def blob_sha(data: bytes) -> str:
    """git 的 blob 哈希：sha1("blob <长度>\\0" + 内容)。"""
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


def local_sha(path: Path) -> str:
    return blob_sha(path.read_bytes())


def download(tok: str, path: str) -> bytes | None:
    """先走 raw，失败退回 contents API。raw 偶尔会被掐连接。"""
    import base64
    url = RAW + urllib.parse.quote(path)
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "site-pull/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception:
            time.sleep(2 * (attempt + 1))
    try:
        d = api("/contents/" + urllib.parse.quote(path), tok)
        return base64.b64decode(d["content"])
    except Exception:
        return None


def make_tag(tok: str, sha: str) -> str:
    stamp = bj_now().strftime("%Y%m%d-%H%M")
    name = f"backup-{stamp}"
    try:
        api("/git/refs", tok, "POST",
            {"ref": f"refs/tags/{name}", "sha": sha})
        print(f"[备份] 线上已打 tag：{name} → {sha[:8]}")
    except urllib.error.HTTPError as e:
        print(f"[备份] tag {name} 没打上（{e.code}），可能是同一分钟重复打")
    return name


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="实际写入本地")
    ap.add_argument("--tag", action="store_true", help="同步前在线上打备份 tag")
    ap.add_argument("--tag-only", action="store_true", help="只打备份 tag")
    args = ap.parse_args()

    tok = token()
    sha = api("/git/ref/heads/main", tok)["object"]["sha"]
    print(f"线上 HEAD：{sha[:8]}")

    if args.tag or args.tag_only:
        make_tag(tok, sha)
        if args.tag_only:
            return

    tree = api(f"/git/trees/{sha}?recursive=1", tok)
    remote: dict[str, str] = {}
    for it in tree.get("tree", []):
        if it.get("type") != "blob":
            continue
        p = it["path"]
        if p.startswith(SYNC_DIRS):
            remote[p] = it["sha"]

    add, changed, same = [], [], 0
    for p, rsha in sorted(remote.items()):
        f = ROOT / p
        if not f.exists():
            add.append(p)
        elif local_sha(f) != rsha:
            changed.append(p)
        else:
            same += 1

    # 本地多出来的（线上没有）：只报告，不删
    extra = []
    for d in SYNC_DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for f in base.rglob("*"):
            if f.is_file():
                rel = f.relative_to(ROOT).as_posix()
                if rel not in remote:
                    extra.append(rel)

    print(f"线上 {len(remote)} 个文件｜一致 {same}｜本地缺 {len(add)}｜有差异 {len(changed)}｜本地多出 {len(extra)}")
    for p in add[:20]:
        print(f"  + {p}")
    if len(add) > 20:
        print(f"  + …另有 {len(add) - 20} 个")
    for p in changed[:20]:
        print(f"  ~ {p}")
    if len(changed) > 20:
        print(f"  ~ …另有 {len(changed) - 20} 个")
    for p in extra[:10]:
        print(f"  ? {p}（线上没有，保留不删）")

    if not args.apply:
        if add or changed:
            print("\n只报告，没有写入。加 --apply 同步到本地。")
        return

    done, failed = 0, []
    for p in add + changed:
        data = download(tok, p)
        if data is None:
            failed.append(p)
            continue
        f = ROOT / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
        done += 1
    if failed:
        print(f"[!] {len(failed)} 个没下下来（网络抖），重跑一次即可：")
        for p in failed:
            print(f"    - {p}")
    print(f"\n[完成] 写入 {done} 个文件")

    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({
        "synced_at": bj_now().isoformat(timespec="seconds"),
        "remote_sha": sha,
        "written": done,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"      基线已记到 {STATE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
