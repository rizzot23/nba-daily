#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""看门狗：每两小时看一眼「今天该出的三样」出没出，缺哪样补哪样。

起因（2026-12-04）：GitHub 的 schedule 当天整个丢了 —— 战报十档、英语一档
一次都没触发，只有文摘延迟 12 小时跑了一次。定时触发是「尽力而为」，靠不住，
所以加一层兜底：当天只要有任意一次 schedule 被投递（四条 workflow 任何一条），
看门狗就把缺的补上。补完照常重建站点、回写仓库。

判据都以「最近一个全部终场的比赛日」为准：
  · 战报：docs/latest.json 的 game_date 是否等于该日
  · 英语：samples/每日英语-*.json 里有没有该日的稿子（北京 15:00 之后才要求）
  · 文摘：samples/ESPN文摘-*.json 里有没有今天的稿子（北京 08:00 之后才要求）

用到时才会跑对应脚本，不缺就什么都不做（一次运行十几秒）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
SCRIPTS = ROOT / "scripts"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

sys.path.insert(0, str(SCRIPTS))
import english_auto as ea          # 复用它的比赛日扫描，口径必须一致


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def set_output(key: str, value: str) -> None:
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def complete_day() -> str:
    """最近一个「全部终场」的比赛日。

    不能直接用 english_auto.pick_game_date：它的门槛是「至少 2 场终场」，
    白天大多数比赛还在打的时候就会把今天认成目标日 —— 战报会缺一半场次。
    战报必须整日打完才能出，所以这里按「有比赛且全部 STATUS_FINAL」判。
    """
    from datetime import date as _date
    today = ea.bj_today()
    for back in range(0, 9):
        day = (today - timedelta(days=back)).isoformat()
        try:
            d = ea.http_json(f"{ea.ESPN}/scoreboard?dates={day.replace('-', '')}", 20)
        except Exception:
            continue
        evs = d.get("events") or []
        if not evs:
            continue
        if all(ea.is_final(e) for e in evs):
            return day
    raise RuntimeError("近 9 天没有整日打完的比赛")


def published_report_date() -> str:
    try:
        return str(json.loads((ROOT / "docs" / "latest.json").read_text(encoding="utf-8"))
                   .get("game_date", ""))
    except Exception:
        return ""


def has_date(pattern: str, day: str) -> bool:
    for p in SAMPLES.glob(pattern):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(d.get("date", ""))[:10] == day:
            return True
    return False


def run(cmd: list[str], env: dict | None = None) -> bool:
    print(f"  $ {' '.join(cmd)}")
    e = {**os.environ, **(env or {})}
    r = subprocess.run(cmd, cwd=ROOT, env=e)
    if r.returncode != 0:
        print(f"  ! 退出码 {r.returncode}")
    return r.returncode == 0


def main() -> int:
    now = bj_now()
    print(f"看门狗运行：{now:%Y-%m-%d %H:%M}（北京时间）")

    try:
        target = complete_day()
    except Exception as e:
        print(f"  扫不到比赛日，跳过：{e}")
        set_output("changed", "false")
        return 0
    print(f"  目标比赛日：{target}")

    did: list[str] = []

    # ① 战报：latest.json 是不是已经到这一天
    pub = published_report_date()
    print(f"  线上战报：{pub or '(读不到)'}")
    if pub < target:
        print(f"  → 补战报 {target}")
        if run([sys.executable, "scripts/fetch_nba.py"],
               {"REPORT_GAME_DATE": target}):
            did.append("战报")

    # ② 英语：同一天有没有稿子（15:00 之后才要求，白天太早别抢跑）
    if now.hour >= 15 and not has_date("每日英语-*.json", target):
        print(f"  → 补英语 {target}")
        if run([sys.executable, "scripts/english_auto.py", "--date", target]):
            did.append("英语")

    # ③ 文摘：今天有没有稿子（08:00 之后才要求）
    today = now.date().isoformat()
    if now.hour >= 8 and not has_date("ESPN文摘-*.json", today):
        print(f"  → 补文摘 {today}")
        if run([sys.executable, "scripts/espn_digest.py"]):
            did.append("文摘")

    if not did:
        print("  三样都在，什么都不用做")
        set_output("changed", "false")
        return 0

    print(f"  补出：{'、'.join(did)}")
    print("  → 重建站点")
    run([sys.executable, "scripts/site_build.py", "--offline", "--out", "docs"])
    set_output("changed", "true")
    set_output("summary", "、".join(did))
    return 0


if __name__ == "__main__":
    sys.exit(main())
