#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中国球员留洋周报（本地原型，不接 GitHub Actions）。

输出体例：跟 NBA 战报一样的文字比分行，不用表格；加粗的一方是球员所在球队。
一场比赛只出一个比分块，下面挂该场所有中国球员；两队都有中国球员时两队都加粗。
排序：比赛日 → 比赛级别（D1 > NJCAA > 美国高中）→ 球队排名（AP 名次 → 赛季胜场）。
评级：沿用战报六档，是绝对标准、不保底；未出场与数据不全不评级。

两种产物：
  *.md    纯文本，本地复核用
  *.html  内联样式富文本，浏览器打开后全选复制，直接粘进公众号编辑器
          （微信会丢 class / <style>，所以样式全部写成 style=""，不用外部 CSS）

汇总口径（用户 2026-11-08 定，11-09 改三章节、改场次）：
  人数按固定名单去重；比赛按场次去重，一场比赛只算 1 场，同一场有两名中国球员
  也只算 1 场（两人各算 1 条出场记录、各评各的）。页面写「N 人 · M 场比赛」。
  六档分布数的是出场记录，页面写「X 次」，不再用「人次」这个词。
  0 的档位整行不写；夯 / 顶级 / 人上人三档把名字列出来，同一人多次标 ×N。
  11-09 起按 NCAA D1 / 美国高中 / 其它 三章分开统计，每章各给人数、场数、六档分布，
  不再只甩一个「合计 19 人」的大总数；无公开比赛记录的人归回本人所属章节。
  每位球员在 G/F/C 后标身高（米），D1 用 ESPN roster 英寸换算、非 D1 用公开报道。
  末尾「名词解释」是用户 11-09 明确要求加的，先定四条、深夜追加第五条 EYBL Scholastic。
  每个日期标题后标该章节当天的比赛场数，例如「11 月 5 日 · 周四 · 2 场」。

数据源全部是 ESPN 公开接口，无需 key：
  scoreboard : /scoreboard?dates=YYYYMMDD&groups=50&limit=400   （groups=50 = Division I）
  summary    : /summary?event=<event_id>                          （boxscore.players，含 starter / didNotPlay）
  roster     : /teams/<id>/roster                                 （--check-roster 核对英文名）
  rankings   : /rankings?season=2027                              （AP Top 25，按 team.id 取名次）
  standings  : /apis/v2/.../standings?season=2027                 （取赛季战绩 overall，不取联盟名次）

不自动做的事：不推算赛季场均、不自己算排名、不推断伤病。
赛季初 standings 的 standingSummary 全校都是 "1st in XXX"（并列第一），
拿它当「赛区第 N」会误导，所以只写 AP 名次 + 赛季战绩。
位置直接用 ESPN 粗位置 G/F/C（用户 2026-11-08 确认），不人工细分。

用法：
  python scripts/ncaa_cn.py --start 2026-11-03 --end 2026-11-08
  python scripts/ncaa_cn.py --start 2026-11-03 --end 2026-11-08 --out samples/中国球员留洋-样例.md
  python scripts/ncaa_cn.py --check-roster
"""
from __future__ import annotations

import argparse
import html
import json
import re
import time
import urllib.request
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
STANDINGS = "https://site.api.espn.com/apis/v2/sports/basketball/mens-college-basketball/standings"
CFG_FILE = Path(__file__).with_name("cn_ncaa_players.json")
LABELS = ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK"]
LEVEL_ORDER = {"D1": 0, "NJCAA": 1, "HS": 2}
LEVEL_CN = {"D1": "NCAA D1", "NJCAA": "NJCAA", "HS": "美国高中"}
WEEK_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
LABEL_CN = {"PTS": "得分", "REB": "篮板", "AST": "助攻", "BLK": "盖帽", "STL": "抢断"}

# 三个章节（用户 2026-11-09 定：NCAA、美高、其它），顺序固定，不要按比赛日混排
SECTIONS = [
    {"key": "NCAA", "title": "NCAA D1", "num": "一"},
    {"key": "HS", "title": "美国高中", "num": "二"},
    {"key": "OTHER", "title": "其它 · NJCAA 等", "num": "三"},
]

# 末尾名词解释（用户 2026-11-09 点名四条，深夜追加第五条 EYBL Scholastic）
# 只回答「这是什么榜 / 什么级别 / 什么联赛」，全部是客观介绍。
# 用户 11-09 深夜明确：不写评级规则，也不写「本篇怎么做」的内部口径
# （「不拿别的榜补位」「本季归属没查到就留白」「换期次时整块替换」等都已删）。
GLOSSARY = [
    ("NCAA D1", "美国大学体育协会的一级联盟，大学篮球的最高级别，约 360 所学校，有全额奖学金和全国锦标赛，逐场技术统计公开可查。"),
    ("AP 前 25", "美联社组织媒体记者每周投票选出的全美 25 强，是舆论榜、不是官方排名，每周都会变。"),
    ("NJCAA", "全美初级学院体育协会，两年制社区大学的联赛。不少球员先在这里打一两年、再转入 NCAA D1，没有统一的公开逐场数据。"),
    ("FAB 50", "Ballislife 媒体评的美国高中男篮全国 50 强。美国高中没有官方统一榜，各家媒体名次不同。2026-27 季前榜是赛季开打前的预测名次，每周更新。"),
    ("EYBL Scholastic", "Nike 旗下 EYBL 的高中组全国联赛，邀请制，成员是全美一批顶尖独立篮球预校，不是州协会的官方联盟，也不是排行榜。2026-27 赛季从 20 校缩为 15 校，林克学院等 7 校退出，成员每年会变。"),
]


def section_of(level: str) -> str:
    """一条记录归到哪个章节。NJCAA 及其余级别进「其它」。"""
    if level == "D1":
        return "NCAA"
    if level == "HS":
        return "HS"
    return "OTHER"


def height_of(cfg: dict, cn: str) -> str:
    """米，两位小数；查不到返回空串，绝不推断。"""
    return cfg.get("heights", {}).get(cn, "") or ""


def height_md(cfg: dict, cn: str) -> str:
    h = height_of(cfg, cn)
    return f" · {h} m" if h else ""

# 栏目配色（用户 2026-11-09 定：三篇富文本同一套色太疲劳，各用一套）
#   A 战报头条 = 皮棕 / 橙（账号主色，scripts/fetch_nba.py + docs/cover.png，不动）
#   B 每日英语 = 靛蓝     （scripts/daily_english.py + brand/covers/02-*.png）
#   C 留洋周报 = 松绿     （本文件 + brand/covers/03-*.png）
# 下面 RATING_COLORS 是评级语义色，三篇共用同一套，不随栏目主题变。
MAIN = "#1f6b58"        # 主色：章节竖条、品牌徽章、汇总卡边框
ACCENT = "#2c8a6e"      # 强调：首发徽章、得分、胜负
SOFT = "#f0f7f3"        # 浅底：汇总卡
SOFT_2 = "#e7f3ed"      # 本队比分底色
SOFT_3 = "#dceae2"      # 卡片竖线 / 位置标签底
DEEP = "#17503f"        # 深字
INK = "#1b2f28"         # 正文墨色

# 与 scripts/fetch_nba.py 的 RATINGS 完全一致，别另造一套色
RATING_COLORS = {
    "夯": "#b91c1c", "顶级": "#c2570f", "人上人": "#8a6a0b",
    "NPC": "#5f6b7a", "拉": "#41697a", "拉完了": "#767676",
    "未出场": "#8a8a94", "不评级": "#a0a0a8", "名单未匹配": "#b45309",
}
GRADE_ORDER = ["夯", "顶级", "人上人", "NPC", "拉", "拉完了", "未出场", "不评级", "名单未匹配"]
NAME_GRADES = {"夯", "顶级", "人上人"}   # 只有这三档列名字

# 常见对手中文名；未收录的保留 ESPN 英文简称，不影响数据口径
OPP_CN = {
    "Seton Hall": "西顿霍尔", "Marist": "马里斯特", "Boston College": "波士顿学院",
    "E Washington": "东华盛顿", "Valparaiso": "瓦尔帕莱索", "Purdue": "普渡",
    "UNC Greensboro": "北卡格林斯伯勒", "Oklahoma": "俄克拉荷马", "Bethesda": "贝塞斯达",
    "Morehead St": "莫尔黑德州立", "La Salle": "拉萨尔", "IU Indy": "印第安纳波利斯",
    "UNC Asheville": "北卡阿什维尔", "North Carolina": "北卡", "Gonzaga": "冈萨加",
}


def esc(s) -> str:
    return html.escape(str(s), quote=False)


def fetch(url: str, retries: int = 2) -> dict:
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if i == retries:
                raise
            time.sleep(1.2 * (i + 1))


def load_cfg() -> dict:
    return json.loads(CFG_FILE.read_text(encoding="utf-8"))


def parse_score(score: str, result: str = "") -> tuple[str, str, bool | None]:
    """人工录入的「72-67」拆成 (本队, 对手, 是否胜)。

    比分缺失就返回 (—, —, None)，页面按「比分未公开」渲染，不编。
    胜负优先用比分判；比分缺失才读 result 里的「胜 / 负」。
    """
    m = re.search(r"(\d{2,3})\s*[-:：]\s*(\d{2,3})", str(score or ""))
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return str(a), str(b), a > b
    if "胜" in str(result or ""):
        return "—", "—", True
    if "负" in str(result or ""):
        return "—", "—", False
    return "—", "—", None


def check_roster(players: list[dict]) -> None:
    """核对英文名是否还在该校名单里；转学会立刻暴露出来。"""
    for p in players:
        try:
            r = fetch(f"{BASE}/teams/{p['team_id']}/roster")
            names = {a.get("displayName", "") for a in r.get("athletes", [])}
            hit = p["en"] in names
            print(f"{'OK  ' if hit else 'MISS'} {p['cn']:<5} {p['en']:<16} {p['school_cn']}")
            if not hit:
                likely = [n for n in names if n.split()[-1].lower() == p["en"].split()[-1].lower()]
                if likely:
                    print(f"      同姓候选：{', '.join(sorted(likely))}")
        except Exception as exc:
            print(f"ERR  {p['cn']} {p['school_cn']}: {exc}")


def ap_rankings(season: int) -> tuple[dict[str, int], str]:
    """AP Top 25 名次，按 team.id 索引。失败返回空表，不猜测。"""
    try:
        d = fetch(f"{BASE}/rankings?season={season}")
        poll = d["rankings"][0]
        out = {}
        for r in poll.get("ranks", []):
            tid = str((r.get("team") or {}).get("id"))
            if tid and r.get("current"):
                out[tid] = r["current"]
        label = f"{poll.get('name', 'AP Top 25')} · {poll.get('occurrence', {}).get('displayValue', '')}".strip(" ·")
        return out, label
    except Exception as exc:
        print(f"  ! AP 排名拉取失败：{exc}")
        return {}, "AP 排名未取到"


def season_records(season: int) -> dict[str, str]:
    """赛季战绩 overall（如 2-0）。不取联盟名次 —— 赛季初全是并列第一，没区分度。"""
    try:
        d = fetch(f"{STANDINGS}?season={season}")
        out = {}
        for conf in d.get("children", []):
            for e in conf.get("standings", {}).get("entries", []):
                tid = str(e.get("team", {}).get("id"))
                rec = next((s.get("displayValue") for s in e.get("stats", [])
                            if s.get("name") == "overall"), None)
                if tid and rec:
                    out[tid] = rec
        return out
    except Exception as exc:
        print(f"  ! 赛季战绩拉取失败：{exc}")
        return {}


def wins_of(rec: str) -> int:
    try:
        return int(rec.split("-")[0])
    except Exception:
        return 0


def scoreboard(day: date) -> list[dict]:
    return fetch(f"{BASE}/scoreboard?dates={day.strftime('%Y%m%d')}&groups=50&limit=400").get("events", [])


def event_meta(event: dict) -> dict:
    comp = event["competitions"][0]
    teams, away_tid, home_tid = {}, None, None
    for c in comp["competitors"]:
        tid = str(c["team"]["id"])
        teams[tid] = {
            "name": c["team"].get("shortDisplayName") or c["team"].get("displayName"),
            "score": c.get("score", ""),
            "winner": bool(c.get("winner")),
        }
        if c.get("homeAway") == "home":
            home_tid = tid
        else:
            away_tid = tid
    return {
        "id": event["id"], "teams": teams,
        "away_tid": away_tid, "home_tid": home_tid,
        "state": comp.get("status", {}).get("type", {}).get("name", ""),
    }


def boxscore_lines(event_id: str, team_id: str) -> dict[str, dict]:
    """该校本场 {英文名: 数据}，含 starter / didNotPlay。"""
    data = fetch(f"{BASE}/summary?event={event_id}")
    result: dict[str, dict] = {}
    for block in data.get("boxscore", {}).get("players", []):
        if str(block.get("team", {}).get("id")) != str(team_id):
            continue
        for group in block.get("statistics", []):
            labels = group.get("labels", [])
            for a in group.get("athletes", []):
                st = dict(zip(labels, a.get("stats", [])))
                st["_dnp"] = bool(a.get("didNotPlay"))
                st["_starter"] = bool(a.get("starter"))
                result[a.get("athlete", {}).get("displayName", "")] = st
    return result


def num(v, default: int = 0) -> int:
    try:
        return int(str(v).strip())
    except Exception:
        return default


def fg_parts(fg: str) -> tuple[int, int, float]:
    """'7-9' -> (7, 9, 0.778)。"""
    try:
        made, att = (int(x) for x in fg.split("-"))
        return made, att, (made / att if att else 0.0)
    except Exception:
        return 0, 0, 0.0


def rate_player(r: dict) -> tuple[str, str] | None:
    """球员单场六档。绝对标准、可复核、不保底；未出场 / 数据不全返回 None。

    门槛全部落在 boxscore 现成字段上，不靠当天排名、不硬凑梯度。
    理由写命中的那条门槛，方便读者复核。
    """
    if r.get("status") != "出场":
        return None
    pts, reb, ast = num(r["PTS"]), num(r["REB"]), num(r["AST"])
    stl, blk, to, mins = num(r["STL"]), num(r["BLK"]), num(r["TO"]), num(r["MIN"])
    made, att, pct = fg_parts(r["FG"])
    doubles = sum(1 for v in (pts, reb, ast) if v >= 10)
    fg = r["FG"]

    # 极端差先判，别让「有出场」把它混进 NPC
    if mins >= 10 and pts == 0 and reb == 0 and ast == 0 and att >= 3:
        return "拉完了", f"{mins} 分钟，{att} 投 0 中，0 分 0 板 0 助"
    if pts >= 30 or (pts >= 25 and pct >= 0.5) or doubles >= 3:
        return "夯", f"{pts} 分，投篮 {fg}，{reb} 板 {ast} 助"
    if pts >= 20 or doubles >= 2 or (pts >= 15 and pct >= 0.6):
        return "顶级", f"{pts} 分，投篮 {fg}，{reb} 板 {ast} 助"
    if pts >= 10:
        return "人上人", f"{pts} 分，投篮 {fg}"
    if pts >= 9 and pct >= 0.6:
        return "人上人", f"{pts} 分，投篮 {fg}（{pct * 100:.0f}%）"
    if reb >= 8 or ast >= 6 or (reb + ast) >= 8:
        return "人上人", f"{reb} 板 {ast} 助，篮板助攻合计 {reb + ast}"
    if stl >= 3 or blk >= 3:
        return "人上人", f"{stl} 抢断 {blk} 盖帽"
    if (att >= 4 and pct <= 0.25 and pts <= 4) or (pts == 0 and mins >= 5) or to >= 4:
        return "拉", f"{mins} 分钟，投篮 {fg}，{pts} 分" + (f"，{to} 次失误" if to >= 3 else "")
    return "NPC", f"{mins} 分钟，{pts} 分 {reb} 板 {ast} 助（投篮 {fg}）"


# ?season= 必须带：不带的话转学生拿到的是上赛季的 game log（淡厚然会显示 35 场）
GAMELOG = ("https://site.web.api.espn.com/apis/common/v3/sports/basketball/"
           "mens-college-basketball/athletes/{}/gamelog?season={}")


def athlete_ids(team_id: str, cache: dict) -> dict[str, str]:
    """校队名单：英文名 → athlete id。一个队只拉一次。"""
    if team_id not in cache:
        try:
            r = fetch(f"{BASE}/teams/{team_id}/roster")
            cache[team_id] = {a.get("displayName", ""): str(a.get("id"))
                              for a in r.get("athletes", []) if a.get("id")}
        except Exception:
            cache[team_id] = {}
    return cache[team_id]


def season_context(aid: str, season: str) -> str:
    """本季出场场次 / 场均分钟 / 近 5 场分钟。

    用户 2026-12-02 问「不上场或打得少能不能抓点信息」：ESPN 的赛后稿只写主力，
    替补连名字都不出现（实测 5 场 0 次提及），球员级新闻接口返回的是联盟通稿。
    所以能自动拿的只有数据本身——把「本季场均多少分钟」摆出来，
    一眼能看出是轮换边缘还是偶发。原因（教练安排 / 伤病）仍走 injuries 人工录入。
    """
    try:
        d = fetch(GAMELOG.format(aid, season))
    except Exception:
        return ""
    labels = d.get("labels") or []
    if "MIN" not in labels:
        return ""
    mi = labels.index("MIN")
    rows: list[tuple[str, int]] = []
    for st in d.get("seasonTypes") or []:
        for cat in st.get("categories") or []:
            for g in cat.get("events") or []:
                stats = g.get("stats") or []
                if len(stats) <= mi:
                    continue
                ev = (d.get("events") or {}).get(str(g.get("eventId")), {})
                rows.append((str(ev.get("gameDate", "")), num(stats[mi])))
    if not rows:
        return ""
    rows.sort(key=lambda x: x[0])
    mins = [m for _, m in rows]
    gp = len(mins)
    if gp < 2:          # 只打了一两场，场均没意义
        return ""
    avg = sum(mins) / gp
    last5 = "、".join(str(x) for x in mins[-5:])
    return f"本季出场 {gp} 场 · 场均 {avg:.1f} 分钟 · 近 5 场 {last5} 分钟"


def add_season_context(games: list[dict], cfg: dict) -> None:
    """本周总出场不到 6 分钟的球员，补一行赛季出场情况。"""
    week_min: dict[str, int] = {}
    for g in games:
        for l in g["lines"]:
            if l.get("status") == "出场":
                week_min[l["cn"]] = week_min.get(l["cn"], 0) + num(l.get("MIN", ""))
            else:
                week_min.setdefault(l["cn"], 0)
    thin = {k for k, v in week_min.items() if v < 6}
    if not thin:
        return
    cache: dict = {}
    done: set[str] = set()
    by_cn = {p["cn"]: p for p in cfg.get("players", []) if p.get("level") == "D1"}
    for g in sorted(games, key=sort_key):
        for l in g["lines"]:
            if l["cn"] not in thin or l["cn"] not in by_cn or l["cn"] in done:
                continue
            done.add(l["cn"])
            p = by_cn[l["cn"]]
            aid = athlete_ids(str(p["team_id"]), cache).get(p["en"], "")
            if not aid:
                continue
            txt = season_context(aid, str(cfg.get("ap_season", "2027")))
            if txt:
                l["season"] = txt


def season_md(l: dict) -> str:
    return f"*赛季：{l['season']}*" if l.get("season") else ""


def season_html(l: dict) -> str:
    if not l.get("season"):
        return ""
    return f'<div style="margin-top:5px;font-size:12px;color:#9a9aa2;">赛季：{esc(l["season"])}</div>'


def collect(start: date, end: date, cfg: dict, ap: dict, recs: dict) -> list[dict]:
    players = cfg["players"]
    injuries = {k: v for k, v in cfg.get("injuries", {}).items() if not k.startswith("_")}
    by_team: dict[str, list[dict]] = {}
    for p in players:
        by_team.setdefault(p["team_id"], []).append(p)

    games: dict[tuple, dict] = {}
    box_cache: dict[tuple[str, str], dict[str, dict]] = {}
    day = start
    while day <= end:
        for event in scoreboard(day):
            meta = event_meta(event)
            hit_teams = [tid for tid in by_team if tid in meta["teams"]]
            if not hit_teams or "FINAL" not in meta["state"]:
                continue  # 未终场不写，避免把空数据当成「表现差」
            key = (day.isoformat(), event["id"])
            if key not in games:
                def side(tid):
                    t = meta["teams"][tid]
                    return {
                        "name": OPP_CN.get(t["name"], t["name"]),
                        "score": t["score"], "ours": tid in hit_teams,
                        "win": t["winner"], "tid": tid,
                    }
                games[key] = {
                    "date": day.isoformat(), "event": event["id"], "level": "D1",
                    "away": side(meta["away_tid"]), "home": side(meta["home_tid"]),
                    "lines": [],
                }
            g = games[key]
            for tid in hit_teams:
                cache_key = (event["id"], tid)
                if cache_key not in box_cache:
                    try:
                        box_cache[cache_key] = boxscore_lines(*cache_key)
                    except Exception as exc:
                        print(f"  ! boxscore 拉取失败 {cache_key}: {exc}")
                        box_cache[cache_key] = {}
                lines = box_cache[cache_key]
                # 本队中文名替换掉英文简称
                school_cn = by_team[tid][0]["school_cn"]
                for side in (g["away"], g["home"]):
                    if side["tid"] == tid:
                        side["name"] = school_cn
                for p in by_team[tid]:
                    st = lines.get(p["en"])
                    line = {
                        "cn": p["cn"], "pos": p.get("pos", "—"),
                        "height": height_of(cfg, p["cn"]),
                        "school": school_cn, "conf": p.get("conf", "—"),
                        "rec": recs.get(tid, "—"), "ap": ap.get(tid),
                        "level": p.get("level", "D1"),
                        "status": "出场", "starter": False,
                        "injury": injuries.get(f"{p['cn']}|{day.isoformat()}"),
                        **{k: "" for k in LABELS},
                    }
                    if st is None:
                        line["status"] = "名单未匹配"
                    elif st.get("_dnp"):
                        line["status"] = "未出场"
                    else:
                        line.update({k: st.get(k, "") for k in LABELS})
                        line["starter"] = bool(st.get("_starter"))
                    g["lines"].append(line)
        day += timedelta(days=1)

    # 非 D1 的人工录入条目，合并进同一条时间线
    for i, mg in enumerate(cfg.get("manual_games", {}).get("entries", [])):
        if not (start.isoformat() <= mg["date"] <= end.isoformat()):
            continue
        a_sc, h_sc, win = parse_score(mg.get("score", ""), mg.get("result", ""))
        games[(mg["date"], f"manual-{i}")] = {
            "date": mg["date"], "event": f"manual-{i}", "level": mg["level"],
            "away": {"name": mg.get("school_cn", "—"), "score": a_sc, "ours": True, "win": win, "tid": ""},
            "home": {"name": mg.get("opponent", "未公开"), "score": h_sc, "ours": False, "win": None, "tid": ""},
            "lines": [{"cn": mg["cn"], "pos": mg.get("pos", "—"),
                       "height": height_of(cfg, mg["cn"]),
                       "status": "人工录入",
                       "school": mg.get("school_cn", "—"), "conf": "—", "rec": "—", "ap": None,
                       "level": mg["level"], "manual": mg}],
        }
    games_list = list(games.values())
    add_season_context(games_list, cfg)
    return games_list


def sort_key(g: dict) -> tuple:
    """比赛日 → 级别 → AP 名次（未上榜排后）→ 赛季胜场。"""
    ranks = [l["ap"] for l in g["lines"] if l.get("ap")]
    best = min(ranks) if ranks else 99
    most_wins = max((wins_of(l.get("rec", "—")) for l in g["lines"]), default=0)
    return (g["date"], LEVEL_ORDER.get(g["level"], 9), best, -most_wins, g["event"])


def line_grade(l: dict) -> str:
    """一条逐场记录归到哪一档。出场按评级，其余按状态。"""
    if l["status"] == "出场":
        rated = rate_player(l)
        return rated[0] if rated else "不评级"
    if l["status"] == "未出场":
        return "未出场"
    if l["status"] == "名单未匹配":
        return "名单未匹配"
    return "不评级"


def watchlist(cfg: dict, games: list[dict]) -> tuple[list[dict], list[dict]]:
    """固定名单 + 本期没有逐场记录的人。

    名单 = D1 players + manual_games 里出现的人 + watchlist_extra。
    与战报焦点球星同口径：不按表现筛人，没记录的人照样列出来。
    """
    roster: dict[str, dict] = {}
    for p in cfg["players"]:
        roster.setdefault(p["cn"], {"cn": p["cn"], "pos": p.get("pos", "—"),
                                    "height": height_of(cfg, p["cn"]),
                                    "level": p.get("level", "D1"), "school": p.get("school_cn", "—")})
    for mg in cfg.get("manual_games", {}).get("entries", []):
        roster.setdefault(mg["cn"], {"cn": mg["cn"], "pos": mg.get("pos", "—"),
                                     "height": height_of(cfg, mg["cn"]),
                                     "level": mg.get("level", "HS"), "school": mg.get("school_cn", "—")})
    for x in cfg.get("watchlist_extra", {}).get("entries", []):
        roster.setdefault(x["cn"], {"cn": x["cn"], "pos": x.get("pos", "—"),
                                    "height": height_of(cfg, x["cn"]),
                                    "level": x.get("level", "HS"), "school": x.get("school_cn", "—")})
    seen = {l["cn"] for g in games for l in g["lines"]}
    return list(roster.values()), [r for cn, r in roster.items() if cn not in seen]


def _acc() -> dict:
    """一个统计容器：总览和每个章节各一份，格式完全一样。"""
    return {
        "people": 0, "game_count": 0, "slots": 0, "no_record": 0,
        "slots_by_grade": Counter(),
        "names_by_grade": {k: Counter() for k in NAME_GRADES},
        "starters_by_grade": {k: Counter() for k in NAME_GRADES},
    }


def _rows(acc: dict) -> list[dict]:
    """六档分布行。0 的档位整行不写；前三档列名字并标首发。"""
    rows = []
    for grade in GRADE_ORDER:
        n = acc["slots_by_grade"].get(grade, 0)
        if not n:
            continue
        names = ""
        if grade in NAME_GRADES:
            parts = []
            for cn, k in sorted(acc["names_by_grade"][grade].items(),
                                key=lambda x: (-x[1], x[0])):
                base = cn if k == 1 else f"{cn} ×{k}"
                s = acc["starters_by_grade"][grade][cn]
                if s == k:
                    base += "（首发）"
                elif s:
                    base += f"（含首发 {s} 场）"
                parts.append(base)
            names = "、".join(parts)
        rows.append({"grade": grade, "count": n, "names": names})
    return rows


def build_summary(games: list[dict], roster: list[dict], missing: list[dict]) -> dict:
    """总览 + 三个章节各自的人数 / 比赛场数 / 六档分布（用户 2026-11-09）。

    一场比赛（一个比分块）= 1 场，同一场挂两名中国球员也只加 1 场，但两人各算
    1 条出场记录、各评各的——所以场数 ≤ 出场记录数。人数按固定名单去重；
    无公开比赛记录的人归回本人所属章节。三章人数 / 场数 / 次数分别相加等于总数。
    """
    total = _acc()
    secs = {s["key"]: _acc() for s in SECTIONS}

    for r in roster:
        total["people"] += 1
        secs[section_of(r["level"])]["people"] += 1
    for m in missing:
        total["no_record"] += 1
        secs[section_of(m["level"])]["no_record"] += 1

    for g in games:
        acc = secs[section_of(g["level"])]
        for a in (total, acc):
            a["game_count"] += 1
        for l in g["lines"]:
            grade = line_grade(l)
            for a in (total, acc):
                a["slots"] += 1
                a["slots_by_grade"][grade] += 1
                if grade in NAME_GRADES:
                    a["names_by_grade"][grade][l["cn"]] += 1
                    if l.get("starter"):
                        a["starters_by_grade"][grade][l["cn"]] += 1

    sections = []
    for s in SECTIONS:
        a = secs[s["key"]]
        sections.append({
            "key": s["key"], "title": s["title"], "num": s["num"],
            "people": a["people"], "game_count": a["game_count"],
            "slots": a["slots"],
            "no_record": a["no_record"], "rows": _rows(a),
            "missing": [m for m in missing if section_of(m["level"]) == s["key"]],
            "games": [g for g in games if section_of(g["level"]) == s["key"]],
        })
    return {
        "people": total["people"], "game_count": total["game_count"],
        "slots": total["slots"],
        "no_record": total["no_record"], "rows": _rows(total),
        "sections": sections,
    }


def score_line(g: dict) -> str:
    if g["home"]["name"] == "未公开" or g["away"]["score"] in ("", "—") or g["home"]["score"] in ("", "—"):
        return f"**{g['away']['name']}** · 对手与球队比分未公开"
    a = f"{g['away']['name']} {g['away']['score']}"
    h = f"{g['home']['name']} {g['home']['score']}"
    if g["away"]["ours"]:
        a = f"**{a}**"
    if g["home"]["ours"]:
        h = f"**{h}**"
    if g["away"]["ours"] and g["home"]["ours"]:
        tag = "双方均有中国球员"
    else:
        ours = g["away"] if g["away"]["ours"] else g["home"]
        tag = "胜" if ours["win"] else "负"
    return f"{a} : {h}（{tag}）"


def context_line(l: dict) -> str:
    rank = f"**AP 第 {l['ap']}**" if l.get("ap") else "未进 AP 前 25"
    return f"{LEVEL_CN.get(l['level'], l['level'])} · {l['conf']} · {rank} · 本季 {l['rec']}"


def context_html(l: dict) -> str:
    """赛区/排名那一行。AP 名次和本季战绩是重点，单独做徽章，别埋在灰字里。"""
    dim = 'color:#8a8a94;font-size:13px;'
    if l.get("ap"):
        rank = (f'<span style="display:inline-block;background:#e0f0e8;color:#17503f;'
                f'font-size:12px;font-weight:bold;padding:0 6px;border-radius:3px;">'
                f'AP 第 {esc(l["ap"])}</span>')
    else:
        rank = f'<span style="{dim}">未进 AP 前 25</span>'
    rec = (f'<span style="color:#4a4a52;font-size:13px;font-weight:bold;">本季 {esc(l["rec"])}</span>')
    return (f'<div style="margin-top:3px;line-height:2;">'
            f'<span style="{dim}">{esc(LEVEL_CN.get(l["level"], l["level"]))} · {esc(l["conf"])} · </span>'
            f'{rank}<span style="{dim}"> · </span>{rec}</div>')


def role_html(l: dict) -> str:
    """首发是重点信息，橙底白字；替补退成浅灰标签。"""
    if l["starter"]:
        return (f'<span style="display:inline-block;background:{ACCENT};color:#ffffff;'
                f'font-size:12px;font-weight:bold;padding:1px 8px;border-radius:3px;'
                f'margin-left:7px;">首发</span>')
    return (f'<span style="display:inline-block;background:#e6efe9;color:#5b7268;'
            f'font-size:12px;padding:1px 8px;border-radius:3px;margin-left:7px;">替补</span>')


def stats_line(l: dict) -> str:
    return (f"{l['PTS']} 分 {l['REB']} 板 {l['AST']} 助 {l['STL']} 断 {l['BLK']} 帽 {l['TO']} 失误"
            f" ｜ 投篮 {l['FG']}、三分 {l['3PT']}、罚球 {l['FT']}")


def manual_bits(mg: dict) -> str:
    """人工录入那一行：位置 → 出场时间 → 逐项数据。备注单独一行。

    备注和统计数据原来用「 · 」串在一起（「得分 6 · 篮板 1 · 美高邀请赛收官战…」），
    读起来像一条数据，所以拆开：数据归数据，场外说明归备注。
    """
    bits = []
    if mg.get("starter") and mg["starter"] != "未公开":
        bits.append(mg["starter"])
    if mg.get("minutes") and str(mg["minutes"]) != "未公开":
        bits.append(f"出场 {mg['minutes']} 分钟")
    stats = " · ".join(f"{LABEL_CN.get(k, k)} {v}" for k, v in mg.get("stats", {}).items())
    if stats:
        bits.append(stats)
    return " · ".join(bits)


def manual_note(mg: dict) -> str:
    return str(mg.get("note") or "").strip()


# ------------------------------------------------- 美高学校排名 / 所属联赛
# 用户 2026-11-09 要求美高也标排名。美国高中没有官方统一榜，各家媒体名次不同，
# 只锁 hs_rankings 里指定的一个榜；查不到写「未进 … 季前 50 强」，
# 不拿别的榜补位、不推断名次、不自行计算。

def hs_meta(cfg: dict, school: str) -> dict | None:
    return cfg.get("hs_rankings", {}).get("schools", {}).get(school)


def hs_md(cfg: dict, school: str) -> str:
    m = hs_meta(cfg, school)
    if not m:
        return ""
    hr = cfg["hs_rankings"]
    bits = [f"**{hr['poll']} 季前第 {m['rank']}**" if m.get("rank")
            else f"未进 {hr['poll']} 季前 50 强"]
    if m.get("prior"):
        bits.append(f"上季第 {m['prior']}")
    if m.get("league"):
        bits.append(m["league"])
    return " · " + " · ".join(bits)


def hs_html(cfg: dict, school: str) -> str:
    m = hs_meta(cfg, school)
    if not m:
        return ""
    hr = cfg["hs_rankings"]
    if m.get("rank"):
        badge = (f'<span style="display:inline-block;background:{SOFT_2};color:{DEEP};'
                 f'font-size:12px;font-weight:bold;padding:1px 8px;border-radius:3px;">'
                 f'{esc(hr["poll"])} 季前第 {m["rank"]}</span>')
    else:
        badge = (f'<span style="display:inline-block;background:#eef0f1;color:#7c828c;'
                 f'font-size:12px;padding:1px 8px;border-radius:3px;">'
                 f'未进 {esc(hr["poll"])} 季前 50 强</span>')
    tail = []
    if m.get("prior"):
        tail.append(f'上季第 {m["prior"]}')
    if m.get("league"):
        tail.append(esc(m["league"]))
    extra = (f'<span style="color:#8a8a94;font-size:12px;margin-left:8px;">'
             f'{" · ".join(tail)}</span>') if tail else ""
    return f'<div style="margin-top:4px;line-height:1.9;">{badge}{extra}</div>'


def source_line(cfg: dict, ap_label: str) -> str:
    """页脚只列客观数据来源，不写「本篇怎么编排」的说明（用户 11-09 深夜）。"""
    base = f"ESPN NCAA D1 逐场 boxscore、{ap_label} 与赛季战绩"
    hr = cfg.get("hs_rankings")
    if hr:
        base += (f"；美高排名取 {hr['poll']} {hr['edition']}榜"
                 f"（{hr['source']}，{hr['as_of']}）")
    base += "；身高 D1 取 ESPN 名单换算、NJCAA 与美高取公开报道，单位米"
    return base


# ---------------------------------------------------------------- Markdown

def render(games: list[dict], start: date, end: date, ap_label: str,
           roster: list[dict], missing: list[dict], cfg: dict) -> str:
    sm = build_summary(games, roster, missing)
    out = [
        f"# 中国球员留洋周报 · {start.year} 年 {start.month} 月 {start.day} 日 — {end.month} 月 {end.day} 日",
        "",
        "> 球不落 ｜ 加粗的一方是球员所在球队，格式为「客队 比分 : 比分 主队」。",
        "",
        "## 本期汇总",
        "",
        f"**中国球员合计 {sm['people']} 人 · {sm['game_count']} 场比赛**",
        "",
    ]
    for s in sm["sections"]:
        out.append(f"- **{s['num']} · {s['title']}** {s['people']} 人 · {s['game_count']} 场比赛")
    out.append("")

    for s in sm["sections"]:
        out += [f"## {s['num']} · {s['title']}", "",
                f"**{s['people']} 人 · {s['game_count']} 场比赛**", ""]
        for row in s["rows"]:
            tail = f" · {row['names']}" if row["names"] else ""
            out.append(f"- **{row['grade']} {row['count']} 次**{tail}")
        if s["no_record"]:
            out.append(f"- 本周无公开比赛记录 {s['no_record']} 人")
        out.append("")

        by_day: dict[str, list[dict]] = {}
        for g in sorted(s["games"], key=sort_key):
            by_day.setdefault(g["date"], []).append(g)

        for d in sorted(by_day):
            dt = date.fromisoformat(d)
            out += [f"### {dt.month} 月 {dt.day} 日 · {WEEK_CN[dt.weekday()]} · {len(by_day[d])} 场", ""]
            for g in by_day[d]:
                out += [score_line(g), ""]
                for l in g["lines"]:
                    h = height_md(cfg, l["cn"])
                    if l["status"] == "人工录入":
                        mg = l["manual"]
                        out += [
                            f"{l['cn']} · {l['pos']}{h}",
                            "",
                            manual_bits(mg),
                            "",
                            *([mg["note"], ""] if mg.get("note") else []),
                            "**不评级**",
                            "",
                            f"> 来源：{mg['source']}",
                            "",
                        ]
                        continue
                    if l["status"] == "未出场":
                        out += [f"{l['cn']} · {l['pos']}{h} · 未出场", "", context_line(l), ""]
                        if season_md(l):
                            out += [season_md(l), ""]
                        if l.get("injury"):
                            out += [f"**未出场** · {l['injury']['reason']}（据 {l['injury']['source']}）", ""]
                        else:
                            out += ["**未出场**", ""]
                        continue
                    if l["status"] == "名单未匹配":
                        out += [f"{l['cn']} · {l['pos']}{h} · **名单未匹配**", ""]
                        continue
                    role = "**首发**" if l["starter"] else "替补"
                    out += [f"{l['cn']} · {l['pos']}{h} · {role} · {l['MIN']} 分钟", "", context_line(l), ""]
                    out += [stats_line(l), ""]
                    if season_md(l):
                        out += [season_md(l), ""]
                    rated = rate_player(l)
                    out += [f"评级 **{rated[0]}** —— {rated[1]}" if rated else "**不评级**", ""]
                out += ["---", ""]

        if s["missing"]:
            out += ["### 本周无公开比赛记录", ""]
            for r in s["missing"]:
                h = height_md(cfg, r["cn"])
                out += [f"{r['cn']} · {r['pos']}{h} · {LEVEL_CN.get(r['level'], r['level'])} · "
                        f"{r['school']}{hs_md(cfg, r['school'])}", ""]
            out += ["---", ""]

    out += ["## 名词解释", ""]
    for term, desc in GLOSSARY:
        out += [f"- **{term}** —— {desc}", ""]
    out += [
        "---",
        "",
        f"*数据来源：{source_line(cfg, ap_label)}*",
        "",
        "*本文内容基于公开赛事数据独立撰写，与 NBA、NCAA 及任何转播平台无关联。*",
        "",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------- 富文本 HTML

FONT = "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif"


def pill(grade: str, text: str | None = None) -> str:
    color = RATING_COLORS.get(grade, "#8a8a94")
    return (f'<span style="display:inline-block;background:{color};color:#ffffff;'
            f'font-size:12px;font-weight:bold;line-height:1.6;padding:2px 9px;'
            f'border-radius:3px;white-space:nowrap;">{esc(text or grade)}</span>')


def summary_html(sm: dict) -> str:
    """顶部总览：合计 + 三章节各自的人数 / 比赛场数，不再只给一个大总数。"""
    cards = []
    for s in sm["sections"]:
        cards.append(
            f'<div style="margin:6px 0;padding:7px 11px;background:#ffffff;'
            f'border-left:3px solid {MAIN};border-radius:3px;font-size:14px;">'
            f'<span style="color:{DEEP};font-weight:bold;">{s["num"]} · {esc(s["title"])}</span>'
            f'<span style="color:{INK};font-weight:bold;margin-left:10px;">'
            f'{s["people"]} 人 · {s["game_count"]} 场比赛</span></div>'
        )
    return (
        f'<section style="background:{SOFT};border-left:4px solid {MAIN};'
        f'padding:14px 16px;margin:18px 0 26px;border-radius:3px;">'
        f'<div style="font-size:17px;font-weight:bold;color:{DEEP};">'
        f'中国球员合计 {sm["people"]} 人 · {sm["game_count"]} 场比赛</div>'
        f'<div style="margin-top:10px;">{"".join(cards)}</div>'
        f'</section>'
    )


def section_summary_html(s: dict) -> str:
    """每个章节开头的汇总：人数 / 比赛场数 + 六档分布 + 无记录人数。"""
    rows = []
    for row in s["rows"]:
        color = RATING_COLORS.get(row["grade"], "#8a8a94")
        label = f"{row['grade']} {row['count']} 次"
        names = ""
        if row["names"]:
            names = (f'<span style="color:{color};font-size:14px;font-weight:bold;'
                     f'margin-left:8px;">{esc(row["names"])}</span>')
        rows.append(f'<div style="margin:5px 0;">{pill(row["grade"], label)}{names}</div>')
    if s["no_record"]:
        rows.append(f'<div style="margin-top:7px;font-size:13px;color:#8a8a94;">'
                    f'本周无公开比赛记录 {s["no_record"]} 人</div>')
    return (
        f'<section style="background:{SOFT};border-left:3px solid {ACCENT};'
        f'padding:11px 14px;margin:10px 0 20px;border-radius:3px;">'
        f'<div style="font-size:15px;font-weight:bold;color:{DEEP};">'
        f'{esc(s["title"])} · {s["people"]} 人 · {s["game_count"]} 场比赛</div>'
        f'<div style="margin-top:7px;line-height:1.9;">{"".join(rows)}</div>'
        f'</section>'
    )


def section_title_html(s: dict) -> str:
    return (
        f'<div style="margin:34px 0 12px;padding:9px 0 9px 13px;background:{SOFT};'
        f'border-left:5px solid {MAIN};font-size:20px;font-weight:bold;color:{DEEP};">'
        f'{s["num"]} · {esc(s["title"])}</div>'
    )


def glossary_html() -> str:
    """末尾名词解释，用户 2026-11-09 点名四条、深夜追加第五条 EYBL Scholastic。"""
    rows = []
    for term, desc in GLOSSARY:
        rows.append(
            f'<div style="margin:0 0 11px;">'
            f'<span style="display:inline-block;background:{SOFT_2};color:{DEEP};'
            f'font-size:13px;font-weight:bold;padding:1px 8px;border-radius:3px;">{esc(term)}</span>'
            f'<div style="font-size:14px;color:#4a4a52;line-height:1.8;margin-top:4px;">'
            f'{esc(desc)}</div></div>'
        )
    return (
        f'<div style="margin:34px 0 12px;padding-left:11px;border-left:4px solid {MAIN};'
        f'font-size:19px;font-weight:bold;color:{INK};">名词解释</div>'
        f'<div style="background:{SOFT};border-radius:4px;padding:14px 16px;">'
        f'{"".join(rows)}</div>'
    )


def score_html(g: dict) -> str:
    def side(s):
        txt = f"{s['name']} {s['score']}"
        if s["ours"]:
            return (f'<span style="background:#e7f3ed;color:#17503f;font-weight:bold;'
                    f'padding:1px 6px;border-radius:3px;">{esc(txt)}</span>')
        return f'<span style="color:#1b2f28;">{esc(txt)}</span>'

    if g["home"]["name"] == "未公开" or g["away"]["score"] in ("", "—") or g["home"]["score"] in ("", "—"):
        # 比分缺失的人工录入条目：只出球队名，别把 win=None 渲染成「负」
        return (
            f'<section style="margin:18px 0 10px;font-size:17px;line-height:2;">'
            f'<span style="background:#e7f3ed;color:#17503f;font-weight:bold;'
            f'padding:1px 6px;border-radius:3px;">{esc(g["away"]["name"])}</span></section>'
        )
    body = f'{side(g["away"])} <span style="color:#b8b8c0;">:</span> {side(g["home"])}'

    if g["away"]["ours"] and g["home"]["ours"]:
        tag, color = "双方均有中国球员", ACCENT
    else:
        ours = g["away"] if g["away"]["ours"] else g["home"]
        tag, color = ("胜", ACCENT) if ours["win"] else ("负", "#9a9aa2")
    return (
        f'<section style="margin:18px 0 10px;font-size:17px;line-height:2;">{body}'
        f'<span style="color:{color};font-weight:bold;font-size:14px;margin-left:8px;">（{tag}）</span></section>'
    )


def height_badge(l: dict) -> str:
    """G/F/C 后面的身高徽章，用户 2026-11-09 要求。查不到就不画，不写「未公开」。"""
    h = l.get("height") or ""
    if not h:
        return ""
    return (f'<span style="background:{SOFT_3};color:{DEEP};font-size:12px;'
            f'font-weight:bold;padding:1px 7px;border-radius:3px;margin-left:6px;">'
            f'{esc(h)} m</span>')


def player_html(l: dict, cfg: dict) -> str:
    head = (f'<div><span style="font-size:16px;font-weight:bold;color:#1b2f28;">{esc(l["cn"])}</span>'
            f'<span style="background:#e6efe9;color:#5b7268;font-size:12px;padding:1px 7px;'
            f'border-radius:3px;margin-left:7px;">{esc(l["pos"])}</span>'
            f'{height_badge(l)}')

    if l["status"] == "人工录入":
        mg = l["manual"]
        return (
            f'<section style="margin:0 0 12px;padding-left:12px;border-left:2px solid #dceae2;">'
            f'{head}</div>'
            f'<div style="font-size:13px;color:#8a8a94;margin-top:3px;">{esc(LEVEL_CN.get(l["level"], l["level"]))}</div>'
            f'{hs_html(cfg, l.get("school", ""))}'
            f'<div style="margin-top:5px;font-size:15px;">{esc(manual_bits(mg))}</div>'
            f'<div style="margin-top:4px;font-size:13px;color:#5b646e;">{esc(manual_note(mg))}</div>'
            f'<div style="margin-top:6px;">{pill("不评级")}</div>'
            f'<div style="margin-top:6px;font-size:12px;color:#a0a0a8;">来源：{esc(mg["source"])}</div>'
            f'</section>'
        )

    if l["status"] == "未出场":
        injury = ""
        if l.get("injury"):
            injury = (f'<span style="color:#b45309;font-size:13px;margin-left:8px;">'
                      f'{esc(l["injury"]["reason"])}（据 {esc(l["injury"]["source"])}）</span>')
        return (
            f'<section style="margin:0 0 12px;padding-left:12px;border-left:2px solid #dceae2;">'
            f'{head}</div>'
            f'{context_html(l)}'
            f'{season_html(l)}'
            f'<div style="margin-top:6px;">{pill("未出场")}{injury}</div>'
            f'</section>'
        )

    if l["status"] == "名单未匹配":
        return (f'<section style="margin:0 0 12px;padding-left:12px;border-left:2px solid #dceae2;">'
                f'{head}</div><div style="margin-top:6px;">{pill("名单未匹配")}</div></section>')

    rated = rate_player(l)
    if rated:
        grade, reason = rated
        grade_html = f'{pill(grade)}<span style="color:#8a8a94;font-size:13px;margin-left:8px;">{esc(reason)}</span>'
    else:
        grade_html = pill("不评级")

    return (
        f'<section style="margin:0 0 12px;padding-left:12px;border-left:2px solid #dceae2;">'
        f'{head}{role_html(l)}'
        f'<span style="color:#7c828c;font-size:13px;margin-left:7px;">{esc(l["MIN"])} 分钟</span></div>'
        f'{context_html(l)}'
        f'<div style="margin-top:5px;font-size:15px;">'
        f'<span style="color:{ACCENT};font-weight:bold;">{esc(l["PTS"])} 分</span> '
        f'{esc(l["REB"])} 板 {esc(l["AST"])} 助 {esc(l["STL"])} 断 {esc(l["BLK"])} 帽 {esc(l["TO"])} 失误'
        f'<span style="color:#a0a0a8;font-size:13px;"> ｜ 投篮 {esc(l["FG"])}、三分 {esc(l["3PT"])}、罚球 {esc(l["FT"])}</span></div>'
        f'{season_html(l)}'
        f'<div style="margin-top:6px;">{grade_html}</div>'
        f'</section>'
    )


def render_html(games: list[dict], start: date, end: date, ap_label: str,
                roster: list[dict], missing: list[dict], cfg: dict) -> str:
    sm = build_summary(games, roster, missing)
    parts = [
        f'<div style="max-width:680px;margin:0 auto;padding:16px 16px 30px;background:#ffffff;'
        f'font-family:{FONT};color:#1b2f28;font-size:16px;line-height:1.75;">',
        f'<div style="margin-bottom:6px;">'
        f'<span style="display:inline-block;background:{ACCENT};color:#ffffff;font-size:13px;'
        f'font-weight:bold;padding:2px 9px;border-radius:3px;">球不落</span>'
        f'<span style="color:#9a9aa2;font-size:13px;margin-left:9px;">中国球员留洋</span></div>',
        f'<div style="font-size:25px;font-weight:bold;color:#1b2f28;letter-spacing:1px;">'
        f'{start.month} 月 {start.day} 日 — {end.month} 月 {end.day} 日</div>',
        f'<div style="font-size:13px;color:#a0a0a8;margin-top:4px;">加粗底色的一方是球员所在球队</div>',
        summary_html(sm),
    ]

    for s in sm["sections"]:
        parts.append(section_title_html(s))
        parts.append(section_summary_html(s))

        by_day: dict[str, list[dict]] = {}
        for g in sorted(s["games"], key=sort_key):
            by_day.setdefault(g["date"], []).append(g)

        for d in sorted(by_day):
            dt = date.fromisoformat(d)
            parts.append(
                f'<div style="margin:24px 0 12px;padding-left:11px;border-left:4px solid {ACCENT};'
                f'font-size:18px;font-weight:bold;color:#1b2f28;">'
                f'{dt.month} 月 {dt.day} 日 · {WEEK_CN[dt.weekday()]}'
                f'<span style="display:inline-block;background:{SOFT_2};color:{DEEP};'
                f'font-size:12px;font-weight:normal;padding:1px 8px;border-radius:3px;'
                f'margin-left:9px;vertical-align:middle;">{len(by_day[d])} 场</span></div>'
            )
            for g in by_day[d]:
                parts.append(score_html(g))
                for l in g["lines"]:
                    parts.append(player_html(l, cfg))
                parts.append('<hr style="border:none;border-top:1px solid #ddeae3;margin:16px 0 4px;">')

        if s["missing"]:
            parts.append(
                f'<div style="margin:24px 0 12px;padding-left:11px;border-left:4px solid {ACCENT};'
                f'font-size:18px;font-weight:bold;color:#1b2f28;">本周无公开比赛记录</div>'
            )
            for r in s["missing"]:
                parts.append(
                    f'<section style="margin:0 0 10px;padding-left:12px;'
                    f'border-left:2px solid #dceae2;">'
                    f'<div><span style="font-size:16px;font-weight:bold;color:#1b2f28;">'
                    f'{esc(r["cn"])}</span>'
                    f'<span style="background:#e6efe9;color:#5b7268;font-size:12px;'
                    f'padding:1px 7px;border-radius:3px;margin-left:7px;">{esc(r["pos"])}</span>'
                    f'{height_badge(r)}'
                    f'<span style="color:#8a8a94;font-size:13px;margin-left:7px;">'
                    f'{esc(LEVEL_CN.get(r["level"], r["level"]))} · {esc(r["school"])}</span></div>'
                    f'{hs_html(cfg, r["school"])}</section>'
                )

    parts.append(glossary_html())
    parts += [
        f'<div style="margin-top:24px;font-size:12px;color:#a0a0a8;line-height:1.8;">'
        f'数据来源：{esc(source_line(cfg, ap_label))}</div>',
        f'<div style="font-size:12px;color:#a0a0a8;">'
        f'本文内容基于公开赛事数据独立撰写，与 NBA、NCAA 及任何转播平台无关联。</div>',
        '</div>',
    ]
    body = "\n".join(parts)
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>中国球员留洋周报</title></head>"
            "<body style=\"margin:0;padding:0;background:#ffffff;\">\n" + body + "\n</body></html>\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", help="美国比赛日 YYYY-MM-DD")
    ap.add_argument("--end", help="美国比赛日 YYYY-MM-DD，默认今天")
    ap.add_argument("--out", help="输出 markdown 路径，不填则只打印")
    ap.add_argument("--no-html", action="store_true", help="只出 markdown，不生成同名 .html")
    ap.add_argument("--check-roster", action="store_true", help="只核对英文名是否还在各校名单")
    args = ap.parse_args()

    cfg = load_cfg()
    if args.check_roster:
        check_roster(cfg["players"])
        return

    end = date.fromisoformat(args.end) if args.end else date.today()
    start = date.fromisoformat(args.start) if args.start else end - timedelta(days=6)
    ranks, ap_label = ap_rankings(cfg.get("ap_season", 2027))
    recs = season_records(cfg.get("ap_season", 2027))
    games = collect(start, end, cfg, ranks, recs)
    roster, missing = watchlist(cfg, games)
    md = render(games, start, end, ap_label, roster, missing, cfg)
    print(md)
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(md, encoding="utf-8")
        print(f"\n[写入] {path}")
        if not args.no_html:
            hp = path.with_suffix(".html")
            hp.write_text(render_html(games, start, end, ap_label, roster, missing, cfg), encoding="utf-8")
            print(f"[写入] {hp}")


if __name__ == "__main__":
    main()
