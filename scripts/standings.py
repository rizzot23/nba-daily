#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""东西部排名：从 ESPN standings 接口拉常规赛排名，归一化后缓存到 samples/standings.json。

用法：
  python scripts/standings.py            # 拉一次并更新 samples/standings.json，打印概览
  python scripts/standings.py --no-save  # 只拉只打印，不写缓存

被 scripts/site_build.py 调用：每次重建站点都会尝试拉一次最新排名，
拉取失败（断网 / 接口临时抽风）自动回落本地缓存，不让站点构建失败。
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "samples" / "standings.json"
TEAMS_ZH = ROOT / "scripts" / "teams_zh.json"

BJ = timezone(timedelta(hours=8))

ESPN_URL = (
    "https://site.api.espn.com/apis/v2/sports/basketball/nba/standings"
    "?region=us&lang=en&contentorigin=espn&level=2&season={season}&seasontype=2"
)

CONF_ORDER = [("east", "东部联盟", "EASTERN"), ("west", "西部联盟", "WESTERN")]
ZONE_PO, ZONE_PLAYIN, ZONE_OUT = "po", "playin", "out"


def season_year(now: datetime | None = None) -> int:
    """NBA 赛季年份：7 月起算新赛季（如 2026-12 → 2026-27 赛季 = 2027）。"""
    now = now or datetime.now(BJ)
    return now.year + 1 if now.month >= 7 else now.year


def _zh_name(team: dict, zh_map: dict) -> str:
    for key in (team.get("displayName"), team.get("shortDisplayName"),
                team.get("location", "") + " " + team.get("name", "")):
        key = (key or "").strip()
        if key in zh_map:
            return zh_map[key]
    return team.get("shortDisplayName") or team.get("displayName") or team.get("abbreviation") or "?"


def _stat(stats: list[dict], *keys: str) -> dict | None:
    """按 name 或 abbreviation 找一条 stat（ESPN 有些条目只有其中一种）。"""
    for s in stats:
        names = (s.get("name"), s.get("abbreviation"))
        if any(k in names for k in keys):
            return s
    return None


def _num(stat: dict | None) -> float | None:
    if not stat:
        return None
    v = stat.get("value")
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(stat.get("displayValue", "")).replace("%", "").strip())
    except ValueError:
        return None


def _office_gb(stat: dict | None) -> str:
    """胜场差：榜首（ESPN 给 "-"）统一显示成 —。"""
    if not stat:
        return "—"
    dv = str(stat.get("displayValue") or "").strip()
    if dv in ("", "-", "0", "0.0"):
        return "—"
    try:
        f = float(dv)
        return "—" if abs(f) < 1e-9 else (f"{f:.1f}")
    except ValueError:
        return dv


def fetch(timeout: int = 15) -> dict:
    """拉 ESPN 常规赛排名并归一化成站点用的结构。失败抛异常。"""
    year = season_year()
    url = ESPN_URL.format(season=year)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; nba-daily-standings/1.0)",
        "Accept": "application/json",
    })
    raw = urllib.request.urlopen(req, timeout=timeout).read()
    data = json.loads(raw)
    children = data.get("children") or []
    if len(children) < 2:
        raise RuntimeError(f"ESPN 排名结构异常：只有 {len(children)} 个分区")

    zh_map = {}
    if TEAMS_ZH.exists():
        try:
            zh_map = json.loads(TEAMS_ZH.read_text(encoding="utf-8"))
        except Exception:
            zh_map = {}

    confs = []
    for (key, zh, en), child in zip(CONF_ORDER, children[:2]):
        entries = ((child.get("standings") or {}).get("entries") or [])
        teams = []
        for e in entries:
            team = e.get("team") or {}
            stats = e.get("stats") or []
            wins = int(round(_num(_stat(stats, "wins", "W")) or 0))
            losses = int(round(_num(_stat(stats, "losses", "L")) or 0))
            pct = _num(_stat(stats, "winPercent", "PCT"))
            if pct is None:
                pct = (wins / (wins + losses)) if (wins + losses) else 0.0
            seed = _num(_stat(stats, "playoffSeed", "SEED"))
            l10_stat = _stat(stats, "Last Ten Games", "L10")
            teams.append({
                "seed": int(round(seed)) if seed else 999,
                "abbr": team.get("abbreviation") or "",
                "name": _zh_name(team, zh_map),
                "en": team.get("displayName") or "",
                "wins": wins,
                "losses": losses,
                "pct": round(pct, 4),
                "gb": _office_gb(_stat(stats, "gamesBehind", "GB")),
                "l10": (l10_stat or {}).get("displayValue") or "",
                "streak": ((_stat(stats, "streak", "STRK") or {}).get("displayValue") or ""),
            })
        # 有 playoffSeed 就按它（官方种子序）；没有就按胜率、胜场降序兜底
        teams.sort(key=lambda t: (t["seed"], -t["pct"], -t["wins"], t["losses"]))
        for i, t in enumerate(teams, 1):
            t["rank"] = i
            t["zone"] = ZONE_PO if i <= 6 else (ZONE_PLAYIN if i <= 10 else ZONE_OUT)
            t.pop("seed", None)
        confs.append({"key": key, "name": zh, "en": en, "teams": teams})

    season_disp = str((data.get("season") or {}).get("displayName") or f"{year - 1}-{str(year)[2:]}")
    season_disp = season_disp.replace("-", "–")
    return {
        "season": season_disp,
        "season_year": year,
        "fetched_at": datetime.now(BJ).strftime("%Y-%m-%d %H:%M"),
        "source": "ESPN",
        "conferences": confs,
    }


def save(data: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8", newline="\n")


def load_cache() -> dict | None:
    if not CACHE.exists():
        return None
    try:
        d = json.loads(CACHE.read_text(encoding="utf-8"))
        return d if d.get("conferences") else None
    except Exception:
        return None


def load(quiet: bool = False) -> dict | None:
    """拉最新；失败回落缓存。都拿不到返回 None。"""
    try:
        d = fetch()
        save(d)
        if not quiet:
            print(f"  · 东西部排名已更新：{d['season']} 赛季 · 截至 {d['fetched_at']}")
        return d
    except Exception as e:
        cache = load_cache()
        if not quiet:
            if cache:
                print(f"  ! 排名拉取失败（{type(e).__name__}: {e}），改用缓存（截至 {cache.get('fetched_at')}）")
            else:
                print(f"  ! 排名拉取失败且无缓存：{type(e).__name__}: {e}")
        return cache


def main() -> int:
    ap = argparse.ArgumentParser(description="拉取 ESPN NBA 东西部排名到 samples/standings.json")
    ap.add_argument("--no-save", action="store_true", help="只打印，不写缓存")
    args = ap.parse_args()
    d = fetch()
    if not args.no_save:
        save(d)
    print(f"{d['season']} 赛季 · 截至 {d['fetched_at']}（北京时间）")
    for conf in d["conferences"]:
        print(f"\n{conf['name']}")
        for t in conf["teams"]:
            mark = {"po": "直通", "playin": "附加赛", "out": "无缘"}[t["zone"]]
            pct = f"{t['pct'] * 100:.1f}%"
            print(f"  {t['rank']:>2}. {t['name']:<6}{t['abbr']:<4} {t['wins']:>2}胜{t['losses']:>2}负 "
                  f"{pct:>6}  胜差 {t['gb']:>5}  近10场 {t['l10']:>4}  [{mark}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
