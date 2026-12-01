#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中国球员留洋周报 · 云端自动跑（每周三 + 周六，北京时间）。

用户 2026-12-02 拍板：留洋从「本机周三手动」改成「云端周三 + 周六自动」。
  · 周三：出上一周（美国上周一 — 上周日）完整周报；
  · 周六：出本周至今（美国本周一 — 昨天）进展版。
两次各出一份、各自归档到 samples/archive/，文件名带区间不互相覆盖。

「本周已出」判断按区间文件名是否存在，而不是 mtime——云端机器的文件时间是
checkout 时间，不可靠。同一区间重复触发直接跳过，幂等。

用 ncaa_cn.py 生成（不变），它是纯 ESPN 公开接口 + 标准库，不依赖额外 key。
固定名单、身高、伤病、美高排名都读 scripts/cn_ncaa_players.json。

用法：
  python scripts/ncaa_auto.py                    # 按北京今天判断是否该出
  python scripts/ncaa_auto.py --force            # 忽略幂等，强制重出
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
ARCHIVE = SAMPLES / "archive"
NCAA_SCRIPT = ROOT / "scripts" / "ncaa_cn.py"
NCAA_OUT = SAMPLES / "中国球员留洋-样例.md"
NCAA_HTML = NCAA_OUT.with_suffix(".html")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def bj_today() -> date:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).date()


def target_range(today: date) -> tuple[date, date] | None:
    """周三 → 上周完整周；周六 → 本周至今。其余日 None。"""
    wd = today.weekday()  # 周一=0
    monday = today - timedelta(days=wd)
    if wd == 2:  # 周三
        return monday - timedelta(days=7), monday - timedelta(days=1)
    if wd == 5:  # 周六
        return monday, today - timedelta(days=1)
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    today = bj_today()
    rng = target_range(today)
    print(f"北京今天 {today}（{'一二三四五六日'[today.weekday()]}）")
    if not rng and not args.force:
        print("  跳过：留洋只在周三 / 周六出。")
        return
    if not rng:  # --force 在非出稿日：默认按「本周至今」
        monday = today - timedelta(days=today.weekday())
        rng = (monday, today - timedelta(days=1))
    start, end = rng
    print(f"  区间：美国 {start} — {end}")

    stem = f"中国球员留洋-{start.isoformat()}_{end.isoformat()}"
    arch_md = ARCHIVE / f"{stem}.md"
    arch_html = ARCHIVE / f"{stem}.html"
    if arch_md.exists() and arch_html.exists() and not args.force:
        print(f"  跳过：该区间已出过（{arch_md.name}），幂等。")
        return

    # 覆盖样稿前备份上一版（人工核过的别丢）
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for src in (NCAA_OUT, NCAA_HTML):
        if src.exists():
            stamp = datetime.fromtimestamp(src.stat().st_mtime).date().isoformat()
            dst = ARCHIVE / f"中国球员留洋-上一版-{stamp}{src.suffix}"
            n = 2
            while dst.exists():
                dst = ARCHIVE / f"中国球员留洋-上一版-{stamp}-{n}{src.suffix}"
                n += 1
            shutil.copy2(src, dst)
            print(f"  备份 {dst.name}")

    subprocess.run([sys.executable, str(NCAA_SCRIPT),
                    "--start", start.isoformat(), "--end", end.isoformat(),
                    "--out", str(NCAA_OUT)], cwd=ROOT, check=True)

    for src, dst in ((NCAA_OUT, arch_md), (NCAA_HTML, arch_html)):
        if src.exists():
            shutil.copy2(src, dst)
            print(f"  归档 {dst.name}")

    # 告诉 workflow 本次真的出了新稿（用于决定是否同步网站 / 回写）
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a", encoding="utf-8") as f:
            f.write("generated=true\n")
    print(f"[完成] 留洋周报 {start} — {end} 已生成")


if __name__ == "__main__":
    main()
