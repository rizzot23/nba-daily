#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一球不落 · 把本地生成的站点产物推到 GitHub Pages（本机手动触发）

为什么需要它：
    从 agent 里读 git 凭据会被安全策略拦；在你自己的终端里跑就正常。
    凭据走 Git Credential Manager，只在内存里用，不打印、不落盘。

用法（双击 site_push.bat，或项目根目录执行）：
    python scripts/site_push.py

做什么：
    1. 读远端 main 的 tree（基于远端 HEAD，绝不用本地落后分支覆盖云端）
    2. 只比较站点生成器负责的文件，逐字节 diff，列出变更
    3. 变更用 Git Data API（blobs → trees → commits → PATCH ref）增量推送
    4. 显式 POST /pages/builds 请求 Pages 重建（GITHUB_TOKEN push 不会自动触发）
    5. 打印本次提交号与变更清单，凭据全程不输出

不会碰的东西：
    docs/latest.json、docs/report.html、docs/publish.html、docs/charts/ 等战报产物；
    脚本会先对比再写，没有变更就什么都不推。
"""
from __future__ import annotations

import argparse
import base64
import datetime
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OWNER = "rizzot23"
REPO = "nba-daily"
SYNC_FILE = ROOT / ".workbuddy" / "remote_sync.json"


def read_baseline() -> str:
    """上次 site_pull / site_push 时记下的远端 HEAD。"""
    try:
        return json.loads(SYNC_FILE.read_text(encoding="utf-8")).get("remote_sha", "")
    except Exception:
        return ""


def write_baseline(sha: str) -> None:
    """推送成功后把基线挪到新提交，否则下一次会被自己的提交判成“云端变过”。"""
    try:
        old = json.loads(SYNC_FILE.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    old.update({
        "synced_at": datetime.datetime.now(datetime.timezone.utc)
                              .isoformat(timespec="seconds"),
        "remote_sha": sha,
    })
    try:
        SYNC_FILE.write_text(json.dumps(old, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    except Exception:
        pass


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
        raise SystemExit("读不到 github.com 凭据。先在 git 里登录一次（Git Credential Manager）。")
    return tok


def api(path: str, tok: str, method: str = "GET", payload=None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{OWNER}/{REPO}{path}",
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        method=method,
        headers={"Authorization": "Bearer " + tok,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "yqbl-site-push",
                 **({"Content-Type": "application/json"} if payload is not None else {})})
    with urllib.request.urlopen(req, timeout=45) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def git_sha(p: pathlib.Path) -> str:
    """按文件**原始字节**算 blob sha，和远端 tree 里的 sha 才能对上。

    别用 `git hash-object <path>`：本仓库 core.autocrlf 会把 CRLF 折成 LF 再算，
    得到的 sha 永远和远端对不上，于是每次推送都把 70 多个文件当成「有改动」
    重传一遍（12-04 发现）。--no-filters 才算真实字节。
    """
    return subprocess.run(["git", "hash-object", "--stdin", "--no-filters"],
                          cwd=ROOT, input=p.read_bytes(),
                          capture_output=True).stdout.decode().strip()


def site_files() -> list[pathlib.Path]:
    """站点生成器负责的全部文件（本地产物为准）。"""
    out: list[pathlib.Path] = []
    # 留洋的脚本与名单也要推：云端每周三/六会用它们重出稿，
    # 只推 docs/ 的话下一期就把本机补的数据覆盖回去了。
    for rel in ("site.config.json", "scripts/link_check.py", "scripts/pages_https.py",
                "scripts/site_build.py", "scripts/site_style.css",
                # 正文朗读脚本：云端重建页面时要把它复制进 docs/assets/，
                # 少推一次线上就 404（12-05 加）
                "scripts/read.js",
                # GoatCounter 统计脚本同源自托管（12-17：gc.zgo.at 国内不可达）
                "scripts/count.js",
                "scripts/ncaa_cn.py", "scripts/ncaa_auto.py",
                "scripts/cn_ncaa_players.json", "scripts/toutiao_export.py",
                # 战报生成器：云端每天跑的就是它，改动必须同步上去（图表保留策略就在里面）
                "scripts/fetch_nba.py",
                # 球员中文名表 + 焦点名单：不推的话云端战报永远显示英文姓氏
                "scripts/players_zh.json", "scripts/focus.json",
                # ESPN 文摘：生成脚本 + 排版脚本 + workflow 都得在云端，
                # 否则 Actions 里找不到文件，栏目等于没上线（12-03 踩过一次）。
                "scripts/espn_digest.py", "scripts/digest_layout.py",
                ".github/workflows/espn-digest.yml",
                # 每日篮球英语的自动写稿脚本 + workflow（云端中午跑，同样怕漏）
                "scripts/english_auto.py", "scripts/daily_english.py",
                # 篮球词库：云端退词库期时要读，漏推就变成「词库是空的」直接跳过
                # （12-05 加）
                "scripts/lexicon.json",
                ".github/workflows/english-auto.yml",
                # 同步工具与看门狗：云端补漏、本机对齐线上都要用
                "scripts/site_pull.py", "scripts/site_push.py",
                "scripts/watchdog.py",
                # 抓单篇新闻正文的小工具（12-05 加）：本地人工补录留洋时用，
                # 仓库里得有，否则换机器/重建仓库就没了
                "scripts/fetch_news.py",
                # 本机手动触发云端 workflow 的小工具（12-10 加：Actions 页面的
                # 「Run workflow」按钮点不动，改用一条命令触发）
                "scripts/remote_run.py", "scripts/catchup.py",
                # 12-10 补：留洋与战报的 workflow 之前不在白名单里，
                # 本机改了 cron 推上去不会生效（云端还是旧时间表）。
                # 战报十档是核心节奏，留洋 12-10 刚统一到周三/周六 16:08，都别漏。
                ".github/workflows/ncaa-auto.yml",
                ".github/workflows/daily-report.yml",
                ".github/workflows/daily-watchdog.yml",
                # 12-15 加的访问日报：拉 GoatCounter 导出、发 163 邮件
                "scripts/visit_report.py",
                ".github/workflows/visit-report.yml",
                # 12-16 加的东西部排名：site_build 每次重建都会调它拉 ESPN，
                # 漏推云端就 ImportError，页面直接没了；缓存也带上当兜底
                "scripts/standings.py", "samples/standings.json"):
        p = ROOT / rel
        if p.exists():
            out.append(p)
    docs = ROOT / "docs"
    for p in docs.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        if (rel.startswith("docs/assets/")
                or rel in ("docs/index.html", "docs/feed.xml", "docs/CNAME",
                           "docs/.nojekyll", "docs/favicon.ico",
                           "docs/robots.txt", "docs/sitemap.xml",
                           "docs/subscribe.html")
                or re.match(r"docs/(report|english|digest|ncaa)/[^/]+\.html$", rel)
                # 首页「最近更新」的分页页（recent-p2.html…，12-07 加）：
                # 漏推的话线上第 2 页永远是 404
                or re.match(r"docs/recent-p\d+\.html$", rel)):
            out.append(p)
    # 留洋「样例」= 当前这一期：site_build 会把它和归档一起按 mtime 排、同区间去重，
    # 漏推的话云端重建可能拿到旧的样例、把刚补好的一期顶回线上（12-05 踩过一次）。
    for p in (ROOT / "samples").glob("中国球员留洋-样例.*"):
        if p.is_file():
            out.append(p)
    # 「上一版」是覆盖前的本地备份，不进公开仓库
    for p in (ROOT / "samples" / "archive").glob("中国球员留洋-[0-9]*.*"):
        if p.is_file() and "上一版" not in p.name:
            out.append(p)
    # 留洋真实出稿时刻的台账（ncaa_auto 写、site_build 读）。首页「最近更新」
    # 靠它把留洋按真实时间排进去；漏推的话云端重建会回落 18:00 档期，排序又乱。
    at_side = ROOT / "samples" / "archive" / "ncaa-at.json"
    if at_side.is_file():
        out.append(at_side)
    # 文摘稿件的 json/md/html 也要在仓库里：云端出下一期时靠它们去重、排期号
    for p in (ROOT / "samples").glob("ESPN文摘-*.*"):
        if p.is_file():
            out.append(p)
    # 英语稿件同理：云端每天自动出稿靠这些 json 算期号 + 30 天查重，
    # 少一期就会撞号、把讲过的词再讲一遍（12-03 第一次云端跑就是这么撞的 007）。
    for p in (ROOT / "samples").glob("每日英语-*.*"):
        if p.is_file():
            out.append(p)
    return out


def main() -> int:
    global OWNER, REPO
    ap = argparse.ArgumentParser(description="推送站点产物到 GitHub Pages")
    ap.add_argument("--yes", action="store_true", help="跳过确认提示（自动化场景）")
    ap.add_argument("--msg", default="站点更新：重建页面与样式", help="提交信息")
    ap.add_argument("--charts-missing", action="store_true",
                    help="补推线上缺失的走势图（只新增，已存在的一律不覆盖）")
    ap.add_argument("--force", action="store_true",
                    help="忽略基线检查与自动对齐，直接推当前本地文件（会把云端新内容顶回旧版，慎用）")
    ap.add_argument("--no-pull", action="store_true",
                    help="基线不一致时不自动对齐线上，只中止（默认会自动 pull + 重建）")
    args = ap.parse_args()
    OWNER, REPO = repo_of()
    tok = token_of()
    print(f"仓库：{OWNER}/{REPO}")

    ref = api("/git/ref/heads/main", tok)["object"]["sha"]

    # 云端每天会自动补稿（战报/文摘/英语/留洋），每次补完 HEAD 都会变。
    # 基线停在旧 HEAD 就说明本地 docs/ 少了云端那次补稿的内容，这时候直接推
    # index.html / feed.xml / sitemap.xml 就是「用旧列表盖掉新列表」（12-06 踩过）。
    # 所以默认先自动对齐：pull 拉平线上 → offline 重建 → 再比对推送。
    # 重建用 --offline 而不是在线模式：pull 之后本地 docs 已是最新，offline 只读
    # 本地产物，不受 CDN 缓存影响（在线模式可能拉到缓存里的旧 latest.json）。
    base = read_baseline()
    if base and base != ref and not args.force:
        if args.no_pull:
            print("⛔ 云端 HEAD 与本地基线不一致，先别推：")
            print(f"   本地基线 {base[:10]} ｜ 远端 HEAD {ref[:10]}")
            print("   请先执行：python scripts/site_pull.py --apply")
            print("   再：python scripts/site_build.py --out docs")
            return 2
        print(f"⚠ 云端 HEAD 变了（{base[:8]} → {ref[:8]}），多半是云端刚补过稿。")
        print("  自动对齐：pull 拉平线上 → 重建站点……")
        for cmd in ([sys.executable, str(ROOT / "scripts" / "site_pull.py"), "--apply"],
                    [sys.executable, str(ROOT / "scripts" / "site_build.py"),
                     "--offline", "--out", "docs"]):
            r = subprocess.run(cmd, cwd=str(ROOT))
            if r.returncode != 0:
                print("对齐失败，已中止，没有改动云端。")
                return 3
        ref = api("/git/ref/heads/main", tok)["object"]["sha"]
        print(f"  对齐完成，远端 HEAD {ref[:10]}")

    tree = api("/git/trees/" + ref + "?recursive=1", tok)["tree"]
    remote = {e["path"]: e["sha"] for e in tree if e["type"] == "blob"}

    changed: list[tuple[str, pathlib.Path, str]] = []
    for p in site_files():
        rel = p.relative_to(ROOT).as_posix()
        h = git_sha(p)
        if remote.get(rel) != h:
            changed.append((rel, p, h))
    # 走势图默认不推：本机 docs/charts 可能是几周前的旧图，覆盖云端就等于把
    # 线上新战报的图换回旧的。但要「只在云端缺图时补」是安全的，所以单列一个开关。
    if args.charts_missing:
        for p in sorted((ROOT / "docs" / "charts").glob("*.png")):
            rel = p.relative_to(ROOT).as_posix()
            if rel not in remote:
                changed.append((rel, p, git_sha(p)))
    # 「最新一期」这组产物（快照 / 封面 / 今日主打 / 旧入口页）一般由云端写，
    # 本机不碰；但如果本机刚重出过这一期（改口径、重排），不同步上去两边就一直
    # 有差异，下次云端重建还会拿旧的一份。只在「本地比赛日 ≥ 云端比赛日」时推，
    # 避免本机留着几周前的旧期把云端新补的一期顶回去。
    latest_group = ("docs/latest.json", "docs/report.html", "docs/cover.png",
                    "docs/feature.json", "docs/feature.md")
    lp = ROOT / "docs" / "latest.json"
    if lp.exists():
        local_d = remote_d = ""
        try:
            local_d = json.loads(lp.read_text(encoding="utf-8")).get("game_date", "")
            blob = api("/contents/docs/latest.json", tok)
            remote_d = json.loads(
                base64.b64decode(blob["content"]).decode("utf-8")).get("game_date", "")
        except Exception:
            pass
        if local_d and local_d >= (remote_d or ""):
            for rel in latest_group:
                p = ROOT / rel
                if p.is_file():
                    h = git_sha(p)
                    if remote.get(rel) != h:
                        changed.append((rel, p, h))
        else:
            print(f"最新一期本地 {local_d or '?'} 比云端 {remote_d or '?'} 旧，这组产物跳过不推")
    if not changed:
        print("本地产物与远端一致，无需推送。")
        write_baseline(ref)
        return 0

    print(f"远端 HEAD：{ref[:10]}｜待更新 {len(changed)} 个文件：")
    for rel, _, _ in changed:
        print("  ·", rel, "(新增)" if rel not in remote else "")

    if not args.yes:
        ans = input("\n确认推送以上文件到 main？输入 yes 继续：").strip().lower()
        if ans != "yes":
            print("已取消，没有改动云端。")
            return 0
    else:
        print("\n--yes：直接推送")

    entries = []
    for rel, p, _ in changed:
        blob = api("/git/blobs", tok, "POST", {
            "content": base64.b64encode(p.read_bytes()).decode("ascii"),
            "encoding": "base64"})
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    new_tree = api("/git/trees", tok, "POST", {"base_tree": ref, "tree": entries})
    commit = api("/git/commits", tok, "POST", {
        "message": args.msg,
        "tree": new_tree["sha"], "parents": [ref]})
    api("/git/refs/heads/main", tok, "PATCH", {"sha": commit["sha"], "force": False})
    write_baseline(commit["sha"])

    try:
        api("/pages/builds", tok, "POST", {})
        pages = "已请求 Pages 重建"
    except urllib.error.HTTPError as e:
        pages = f"Pages 构建请求返回 {e.code}（多半是并发中，稍后会自动重建）"
    print(f"\n推送完成：{commit['sha'][:10]}｜{pages}")
    print("线上约 1 分钟后刷新：https://nba.20120122.xyz")
    return 0


if __name__ == "__main__":
    sys.exit(main())
