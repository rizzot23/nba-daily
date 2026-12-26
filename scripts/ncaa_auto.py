#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中国球员留洋周报 · 云端自动跑（每周三 + 周六，北京时间）。

用户 2026-12-02 拍板：留洋从「本机周三手动」改成「云端周三 + 周六自动」。
用户 2026-12-10 改口径：**区间接续，不回头重复**。
  · 每期都是「上期结束日的次日 → 昨天」，周三接周六、周六接周三；
  · 原先「周三出上周完整周、周六出本周至今」两期同起点（周一），
    周三那期必然把周六已发的 12-01~12-04 原样再讲一遍
    （12-09 实证：29 场里 11 场重复，真正新增只有 12-05/12-06 的 7 场）。
每期各归档到 samples/archive/，文件名带区间不互相覆盖，同时把真实出稿时刻
写进 samples/archive/ncaa-at.json（首页「最近更新」按它排时间序）。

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
import json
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


def last_end() -> date | None:
    """归档里最晚一期的结束日（文件名 中国球员留洋-YYYY-MM-DD_YYYY-MM-DD.md）。"""
    best = None
    for p in ARCHIVE.glob("中国球员留洋-????-??-??_????-??-??.md"):
        try:
            end = date.fromisoformat(p.stem.rsplit("_", 1)[1])
        except Exception:
            continue
        if best is None or end > best:
            best = end
    return best


def latest_range() -> tuple[date, date] | None:
    """归档里最近一期的区间（强制重出时用：改口径、补数据后回来重排这一期）。"""
    best = None
    for p in ARCHIVE.glob("中国球员留洋-????-??-??_????-??-??.md"):
        body = p.stem[len("中国球员留洋-"):]
        try:
            s, e = (date.fromisoformat(x) for x in body.split("_"))
        except Exception:
            continue
        if best is None or e > best[1]:
            best = (s, e)
    return best


def rolling_range(today: date) -> tuple[date, date] | None:
    """接着上一期往后走：上期结束日的次日 → 昨天。没有新比赛就 None。"""
    yesterday = today - timedelta(days=1)
    start = (last_end() or yesterday - timedelta(days=6)) + timedelta(days=1)
    if start > yesterday:
        return None
    return start, yesterday


def target_range(today: date) -> tuple[date, date] | None:
    """周三 / 周六出稿，区间接续，其余日 None。

    12-10 改：原先是「周三出上周完整周、周六出本周至今」，两期起点同为周一，
    于是周三那期必然把周六已发过的 12-01~12-04 原样再讲一遍（12-09 实证：
    29 场里 11 场重复，真正新增只有 12-05/12-06 的 7 场）。
    现在周三接周六、周六接周三，两期首尾相接，一场不漏也一场不重。
    """
    if today.weekday() not in (2, 5):   # 周三=2、周六=5
        return None
    return rolling_range(today)


def has_any_game(start: date, end: date) -> bool:
    """区间内到底有没有比赛可写：D1 记分板 + 人工补录的美高 / NJCAA。

    12-10 用户定：NCAA 三月底就打完，6–9 月全线空档，别再出「本周无公开比赛
    记录 N 人」这种空周报——读者点开一个一个字没用的周报，比停更更糟。

    判据必须看原始赛程，不能看生成结果：生成失败和真没比赛都会得到空列表，
    前者要报错、后者要静默跳过。人工补录的美高/NJCAA 没有接口（见 MEMORY），
    只在 cn_ncaa_players.json 的 manual_games 里，必须一起算。

    12-26 踩坑：原来只要 scoreboard(day) 非空就算「有比赛」——12-23 全美有
    10 场（Seton Hall/St John's 等），但 13 个中国球员所在队一场没打，
    12-24/25 圣诞假期 0 场，结果闸门没拦住，出了一期「19 人 · 0 场」空周报。
    改成只认「名单内球队」的已终场比赛（跟 collect() 的命中条件一致）。
    """
    try:
        if str(ROOT / "scripts") not in sys.path:
            sys.path.insert(0, str(ROOT / "scripts"))
        import ncaa_cn
    except Exception as e:
        print(f"  赛程检查失败，按有比赛处理：{e}")
        return True
    try:
        cfg = json.loads((ROOT / "scripts" / "cn_ncaa_players.json")
                         .read_text(encoding="utf-8"))
    except Exception:
        return True
    team_ids = {str(p.get("team_id")) for p in (cfg.get("players") or [])
                if p.get("level") == "D1" and p.get("team_id")}
    if not team_ids:      # 名单读不到就别拦，宁可多出一期也别整季停更
        return True
    d = start
    while d <= end:
        try:
            for ev in ncaa_cn.scoreboard(d):
                meta = ncaa_cn.event_meta(ev)
                if ("FINAL" in str(meta.get("state", ""))
                        and any(tid in meta.get("teams", {}) for tid in team_ids)):
                    return True
        except Exception:
            pass
        d += timedelta(days=1)
    for mg in (cfg.get("manual_games") or {}).get("entries") or []:
        try:
            md = date.fromisoformat(str(mg.get("date") or "")[:10])
        except Exception:
            continue
        if start <= md <= end:
            return True
    return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    today = bj_today()
    rng = target_range(today)
    print(f"北京今天 {today}（{'一二三四五六日'[today.weekday()]}）")
    if not rng:
        if not args.force:
            print("  跳过：留洋只在周三 / 周六出。")
            return
        # --force：有新媒体就出接续区间，没有就重出最近这一期
        # （改了区间口径或补录数据后，回来把已发的那期重排一遍）
        rng = rolling_range(today) or latest_range()
        if not rng:
            print("  跳过：没有可重出的期。")
            return
    if not rng:  # --force 在非出稿日：也按接续区间补（上期结束日的次日 → 昨天）
        rng = rolling_range(today)
        if not rng:
            print("  跳过：没有需要补的新比赛。")
            return
    start, end = rng
    print(f"  区间：美国 {start} — {end}")

    # 休赛期闸门（12-10 用户定）：区间内一场比赛都没有就停更，不出空周报。
    # --force 是人工重排已发期用的，放行。
    if not args.force and not has_any_game(start, end):
        print("  区间内没有任何比赛（休赛期），本期不出空周报")
        out_path = os.environ.get("GITHUB_OUTPUT")
        if out_path:
            with open(out_path, "a", encoding="utf-8") as f:
                f.write("generated=false\n")
        return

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

    # 记下这一期的真实出稿时刻（北京）。首页「最近更新」要按真实出稿时间倒序，
    # 但 md/html 里只有比赛日、云端 checkout 的 mtime 又是 checkout 时间，都不可靠，
    # 所以在归档旁边带一份小台账（slug → "YYYY-MM-DD HH:MM"）。
    # 12-10 用户：「留洋没排在最近更新最前面，不是统一按时间倒序吗」——
    # 根因就是这里没有真实时间，只能回落档期 18:00，又被日期 +1 推到两天前。
    sidecar = ARCHIVE / "ncaa-at.json"
    try:
        at_map = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    except Exception:
        at_map = {}
    at_map[f"{start.isoformat()}_{end.isoformat()}"] = (
        datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    sidecar.write_text(json.dumps(dict(sorted(at_map.items())), ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print(f"  记下出稿时刻 {at_map[f'{start.isoformat()}_{end.isoformat()}']}")

    # 告诉 workflow 本次真的出了新稿（用于决定是否同步网站 / 回写）
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a", encoding="utf-8") as f:
            f.write("generated=true\n")
    print(f"[完成] 留洋周报 {start} — {end} 已生成")


if __name__ == "__main__":
    main()
