#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下一比赛日完整赛程（北京时间）：拉 ESPN scoreboard，归一化后缓存到 samples/schedule.json。

用法：
  python scripts/schedule.py 2026-12-26     # 拉这一天（美国东部比赛日）全部比赛
  python scripts/schedule.py --show         # 只看当前缓存

被 scripts/site_build.py 调用：战报栏目页「下一日重点比赛」链接到的
/report/schedule.html 用它出数据。拉取失败自动回落缓存，不让构建失败。
注意：只给开赛时间与对阵，不出比分——比分以当天战报为准。
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "samples" / "schedule.json"
TEAMS_ZH = ROOT / "scripts" / "teams_zh.json"
BJ = timezone(timedelta(hours=8))
ESPN = ("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
        "scoreboard?dates={ymd}")


def _zh() -> dict:
    try:
        return json.loads(TEAMS_ZH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _zh_name(team: dict, table: dict) -> str:
    for k in (team.get("displayName"), team.get("shortDisplayName"),
              (team.get("location") or "") + " " + (team.get("name") or "")):
        k = (k or "").strip()
        if k in table:
            return table[k]
    return team.get("displayName") or team.get("shortDisplayName") or "?"


def _national(comp: dict) -> list[str]:
    out: list[str] = []
    for b in comp.get("broadcasts") or []:
        if b.get("market") != "national":
            continue
        for n in b.get("names") or []:
            if n not in out:
                out.append(n)
    return out


def fetch(date_iso: str) -> dict:
    """拉某天（美国比赛日 YYYY-MM-DD）的全部比赛，按北京时间排序。"""
    d = datetime.strptime(date_iso, "%Y-%m-%d")
    url = ESPN.format(ymd=d.strftime("%Y%m%d"))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (qiubuluo)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.loads(r.read().decode("utf-8"))
    table = _zh()
    games = []
    for e in payload.get("events") or []:
        comp = (e.get("competitions") or [{}])[0]
        sides = {}
        for c in comp.get("competitors") or []:
            side = c.get("homeAway")
            if side not in ("home", "away"):
                continue
            team = c.get("team") or {}
            rec = ""
            for rr in c.get("records") or []:
                if rr.get("type") in ("total", None) and rr.get("summary"):
                    rec = rr["summary"]
                    break
            sides[side] = {"name": _zh_name(team, table), "record": rec}
        if len(sides) != 2:
            continue
        iso = e.get("date") or comp.get("date") or ""
        try:
            bj = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(BJ)
        except ValueError:
            continue
        games.append({
            "id": str(e.get("id") or ""),
            "away": sides["away"]["name"],
            "home": sides["home"]["name"],
            "away_record": sides["away"]["record"],
            "home_record": sides["home"]["record"],
            "start": int(bj.timestamp() * 1000),
            "bj_date": f"{bj.month}月{bj.day}日",
            "bj_date_iso": bj.strftime("%Y-%m-%d"),
            "bj_time": bj.strftime("%H:%M"),
            "national": _national(comp),
        })
    games.sort(key=lambda g: (g["start"], g["bj_time"]))
    return {
        "date": date_iso,
        "fetched_at": datetime.now(BJ).strftime("%Y-%m-%d %H:%M"),
        "source": "ESPN",
        "games": games,
    }


def cached() -> dict | None:
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("games") is not None else None
    except Exception:
        return None


def load(date_iso: str) -> dict | None:
    """先拉最新；拉不到（断网/接口抽风）只接受同一天的缓存，日期对不上就返回 None。"""
    try:
        d = fetch(date_iso)
        if not d["games"]:
            raise RuntimeError("ESPN 返回 0 场")
        CACHE.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8")
        return d
    except Exception as e:
        c = cached()
        if c and c.get("date") == date_iso and c.get("games"):
            print(f"  ! 赛程拉取失败（{type(e).__name__}: {e}），用缓存 {date_iso}")
            return c
        print(f"  ! 赛程不可用（{type(e).__name__}: {e}）")
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("date", nargs="?", help="美国比赛日 YYYY-MM-DD")
    ap.add_argument("--show", action="store_true", help="打印当前缓存")
    args = ap.parse_args()
    if args.show or not args.date:
        d = cached()
        if not d:
            print("暂无缓存")
            return 1
    else:
        d = fetch(args.date)
        CACHE.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8")
    print(f"{d['date']}（美国比赛日）· {len(d['games'])} 场")
    for g in d["games"]:
        tv = " · " + "/".join(g["national"]) if g.get("national") else ""
        print(f"  {g['bj_date_iso']} {g['bj_time']}  {g['away']} @ {g['home']}{tv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
