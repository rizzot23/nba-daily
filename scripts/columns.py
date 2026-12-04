#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一球不落 · 本机一键跑「每日英语 + 中国球员留洋追踪」（不接 GitHub Actions）

用户 2026-11-10 拍板：两个栏目**只在本机一键跑**，产物留本地，不接云端
自动任务、不建计划任务、不把稿件同步进公开仓库。战报仍走原来的
daily-report.yml + catchup.bat，两条链路互不影响。

用法（项目根目录双击 columns.bat，或命令行）：
    python scripts/columns.py              # 跑「今天该出」的栏目
    python scripts/columns.py --force      # 两个都强制重跑（补跑 / 验证用）

节奏：
  ① 每日英语：内容由人写进 samples/每日英语-NNN.json，本脚本只负责排版。
     取期号最大的一份；同名 .md/.html 已存在且比 JSON 新就跳过，
     绝不重复发旧期（001 期的日期是写死的，重复出会显示旧日期）。
     我改了旧 JSON 或新写了一期，下次双击自动出新版。
  ② 留洋：周更，**北京周三**出上一周（美国上周一 — 上周日）。
     周三没开电脑也没关系，周三到周日之间第一次双击会补出；
     出稿后同名 .html 的日期已过本周三就跳过，一周只出一次。
     每期同时归档到 samples/archive/，覆盖前先把上一版备份好。

版权红线（每日英语）：每期最多引 1-2 句英文原句 + 少量短片段并标出处，
中文复述 / 释义 / 例句必须自写；优先熟词生义 / 固定搭配，30 天不重复。
脚本不生成、不改写任何内容，只调用 daily_english.py 排版。
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
ARCHIVE = SAMPLES / "archive"
ENGLISH_SCRIPT = ROOT / "scripts" / "daily_english.py"
NCAA_SCRIPT = ROOT / "scripts" / "ncaa_cn.py"
NCAA_OUT = SAMPLES / "中国球员留洋-样例.md"      # 发布台 ③ 写死的路径，别改文件名
NCAA_HTML = NCAA_OUT.with_suffix(".html")

if hasattr(sys.stdout, "reconfigure"):
    # line_buffering：管道 / 双击 bat 时父进程的提示都要即时出现，别被子进程的
    # 大段 markdown 输出挤到后面去（ncaa_cn.py 会把整篇稿子 print 出来）。
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def bj_today() -> date:
    """北京日期。GitHub Actions / Windows 本机时区都不一定准，统一用 UTC+8。"""
    return (datetime.now(timezone.utc) + timedelta(hours=8)).date()


def run(script: Path, *args: str) -> None:
    cmd = [sys.executable, str(script), *args]
    print("  $ " + " ".join(Path(x).name if x.endswith((".py", ".json", ".md")) else x
                           for x in cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)


def mtime_date(p: Path) -> date:
    return date.fromtimestamp(p.stat().st_mtime)


def backup_old() -> None:
    """覆盖留洋样稿前，把上一版存进 archive，别把人工核过的稿子弄丢。"""
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    stamp = mtime_date(NCAA_OUT).isoformat() if NCAA_OUT.exists() else "unknown"
    for src in (NCAA_OUT, NCAA_HTML):
        if not src.exists():
            continue
        dst = ARCHIVE / f"中国球员留洋-上一版-{stamp}{src.suffix}"
        n = 2
        while dst.exists():
            dst = ARCHIVE / f"中国球员留洋-上一版-{stamp}-{n}{src.suffix}"
            n += 1
        shutil.copy2(src, dst)
        print(f"  备份 {dst.name}")


def do_english(force: bool) -> None:
    print("\n① 每日英语")
    jsons = sorted(
        (p for p in SAMPLES.glob("每日英语-*.json")
         if re.search(r"(\d+)$", p.stem)),
        key=lambda p: int(re.search(r"(\d+)$", p.stem).group(1)),
    )
    if not jsons:
        print("  跳过：samples/ 下没有每日英语-NNN.json，先写一期内容。")
        return
    src = jsons[-1]
    md, html = src.with_suffix(".md"), src.with_suffix(".html")
    fresh = (md.exists() and html.exists()
             and md.stat().st_mtime >= src.stat().st_mtime
             and html.stat().st_mtime >= src.stat().st_mtime)
    if fresh and not force:
        print(f"  跳过：第 {re.search(r'(\d+)$', src.stem).group(1)} 期已排版，"
              f"没有新内容（{html.name}）。")
        return
    run(ENGLISH_SCRIPT, str(src))
    print(f"  产物：{md}  /  {html}")


def do_ncaa(force: bool) -> None:
    print("\n② 中国球员留洋追踪")
    today = bj_today()
    week_monday = today - timedelta(days=today.weekday())
    due = week_monday + timedelta(days=2)              # 北京周三
    start = week_monday - timedelta(days=7)            # 美国上周一
    end = week_monday - timedelta(days=1)              # 美国上周日

    if today < due and not force:
        print(f"  跳过：今天北京 {today}（{'一二三四五六日'[today.weekday()]}），"
              f"留洋固定北京周三 {due} 出上一周（{start} — {end}）。")
        print("        想现在补跑：columns.bat --force")
        return
    if NCAA_HTML.exists() and mtime_date(NCAA_HTML) >= due and not force:
        print(f"  跳过：本周已出过（{mtime_date(NCAA_HTML)}），一周只出一次。")
        return

    backup_old()
    run(NCAA_SCRIPT, "--start", start.isoformat(), "--end", end.isoformat(),
        "--out", str(NCAA_OUT))
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for src in (NCAA_OUT, NCAA_HTML):
        dst = ARCHIVE / f"中国球员留洋-{start.isoformat()}_{end.isoformat()}{src.suffix}"
        shutil.copy2(src, dst)
        print(f"  归档 {dst.name}")
    print(f"  产物：{NCAA_OUT}  /  {NCAA_HTML}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="忽略「已排版 / 未到周三 / 本周已出」，两个栏目都重跑")
    args = ap.parse_args()

    print("一球不落 · 本机栏目一键跑" + ("（强制）" if args.force else ""))
    print(f"北京今天 {bj_today()} ｜ 产物只在本地，不接云端任务")
    do_english(args.force)
    do_ncaa(args.force)
    print("\n下一步：浏览器打开对应 .html → 全选 → 复制 → 粘进公众号编辑器。")
    print("头图在 brand/covers/，② 用 02-每日英语-800x800.png，③ 用 03-中国球员留洋-800x800.png。")


if __name__ == "__main__":
    main()
