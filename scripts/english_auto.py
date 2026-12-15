#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日篮球英语 · 自动写一期（DeepSeek）+ 排版。

2026-12-02 曾是「只在本机手动跑」，2026-12-03 用户改口要求自动化：
现在两条路都能走 —— 本机 `english.bat`，或云端 `.github/workflows/english-auto.yml`
（北京时间下午 15:40 跑一次，需在仓库配 Secret `DEEPSEEK_API_KEY`）。
云端跑时靠「同一比赛日只出一期」的幂等判断，不会重复出稿。

流程：
  1. 拉北京今天对应的美国比赛日（默认最近一个已终场日）ESPN 赛后稿；
  2. 把 headline / description / story 节选交给 DeepSeek，选一个熟词生义
     或固定搭配，按 samples/每日英语-NNN.json 的字段写一期内容；
  3. 两层硬校验：
     · 英文原句必须逐字出现在当天素材里（防编造出处 / 版权红线）；
     · 词不能和过去 30 期重复（维护已讲词表）；
  4. 写出 samples/每日英语-NNN.json 并调 daily_english.py 排版。

Key 来源（按优先级，都不进公开仓库）：
  · 环境变量 DEEPSEEK_API_KEY（本机 setx 或临时设置）
  · 项目根 .workbuddy/deepseek.key（已 gitignore）

用法：
  python scripts/english_auto.py                  # 自动挑比赛日 + 期号
  python scripts/english_auto.py --date 2026-11-30  # 指定比赛日
  python scripts/english_auto.py --dry-run        # 只拉素材和写 prompt，不调 API
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
LEXICON = ROOT / "scripts" / "lexicon.json"
KEY_FILE = ROOT / ".workbuddy" / "deepseek.key"
API_URL = "https://api.deepseek.com/chat/completions"
# deepseek-chat / deepseek-reasoner 两个旧名 2026-07-24 起弃用（官方公告），
# 优先用新名 deepseek-v4-flash，失败再退回旧名，免得哪天旧名被彻底关掉就哑了。
MODELS = ["deepseek-v4-flash", "deepseek-chat"]
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
# 队名中英对照：文摘的中文标题/解读里常写「热火」「奇才」，只拿英文昵称对撞会漏
try:
    TEAMS_ZH = json.loads((ROOT / "scripts" / "teams_zh.json").read_text(encoding="utf-8"))
except Exception:
    TEAMS_ZH = {}
# 队名英文写法（全名 + 昵称），译名回填时用来把「Golden State Warriors」
# 从候选人名里剔掉，免得把队名当成球员名换进去。
TEAM_EN = ({k.lower() for k in TEAMS_ZH}
           | {k.split()[-1].lower() for k in TEAMS_ZH if " " in k})
try:
    PLAYERS_ZH = json.loads((ROOT / "scripts" / "players_zh.json").read_text(encoding="utf-8"))
except Exception:
    PLAYERS_ZH = {}

# 译名表里的「_alias」段：模型自己音译出来的名字 → 表里的标准名（森贡 → 申京）。
# 键以下划线开头，跟英文键天然分开，_name_maps 遍历时按前缀跳过。
NAME_ALIAS = dict(PLAYERS_ZH.pop("_alias", {}) or {})
# 「_nickname」段：英文名/简称 → 中文（LeBron → 詹姆斯、KD → 杜兰特）。
# 只收不会认错人的：Nikola 有约基奇和武切维奇、Jalen 有四个，这类一律不收，
# 留着英文比换错人强。全名和姓氏的覆盖见 _name_maps。
_RAW_NICK = dict(PLAYERS_ZH.pop("_nickname", {}) or {})
NAME_NICK = {k.lower(): v for k, v in _RAW_NICK.items()}
# 全大写缩写（KD / AD / CP3 / KAT）只按原样换：小写 ad 是英文「广告」、ja 可能是别的词
NAME_NICK_UPPER = {k.lower() for k in _RAW_NICK if k.isupper()}
PLAYERS_ZH = {k: v for k, v in PLAYERS_ZH.items() if not k.startswith("_")}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def bj_today() -> date:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).date()


def get_key() -> str:
    k = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if k:
        return k
    if KEY_FILE.exists():
        return KEY_FILE.read_text(encoding="utf-8").strip()
    raise RuntimeError(
        "没找到 DeepSeek API Key。云端在仓库 Secret 加 DEEPSEEK_API_KEY；"
        "本机用 setx DEEPSEEK_API_KEY \"sk-...\" 或写进 .workbuddy/deepseek.key")


def http_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as f:
        return json.load(f)


def is_final(e: dict) -> bool:
    return e.get("status", {}).get("type", {}).get("name") == "STATUS_FINAL"


def pick_game_date(given: str | None, wait: bool = False) -> str:
    """指定日用指定的；否则从北京今天往前找最近一个全终场比赛日。

    wait=True（云端跑）时，如果今天已有比赛、但还没全终场，就先等一会儿：
    最后一场刚打完的十几分钟里，赛后稿还没挂出来。
    最多等 25 分钟，等不到就用已终场的那部分出稿。
    """
    if given:
        return given
    today = bj_today()
    for back in range(0, 9):
        day = (today - timedelta(days=back)).isoformat()
        u = f"{ESPN}/scoreboard?dates={day.replace('-', '')}"
        try:
            d = http_json(u, 20)
        except Exception:
            continue
        evs = d.get("events") or []
        if not evs:
            continue
        finished = [e for e in evs if is_final(e)]
        if len(finished) < 2:
            continue
        if wait and back == 0 and len(finished) < len(evs):
            for _ in range(5):
                print(f"  今天还有 {len(evs) - len(finished)} 场没终场，等 5 分钟再看…")
                time.sleep(300)
                try:
                    d = http_json(u, 20)
                except Exception:
                    continue
                evs = d.get("events") or evs
                finished = [e for e in evs if is_final(e)]
                if len(finished) >= len(evs):
                    break
        return day
    raise RuntimeError("近 9 天没找到有 >=2 场已终场的比赛日")


def collect_material(game_date: str) -> tuple[list[dict], str]:
    """拉当天所有终场赛后稿，返回 (素材列表, 拼接文本)。"""
    u = f"{ESPN}/scoreboard?dates={game_date.replace('-', '')}"
    d = http_json(u)
    out = []
    for e in d.get("events") or []:
        if e.get("status", {}).get("type", {}).get("name") != "STATUS_FINAL":
            continue
        comp = (e.get("competitions") or [{}])[0]
        teams, sides = [], []
        for side in comp.get("competitors") or []:
            tm = side.get("team", {}) or {}
            teams.append(f"{tm.get('displayName', '')} {side.get('score', '')}")
            # 每队留一组别名（英文昵称 + 中文短名），判断「文摘写的是不是这场」
            # 要两队同时命中才算，单看某一队会把生涯回顾稿误判（里面常顺带提到别人）
            alias = [x for x in (tm.get("name"), tm.get("shortDisplayName")) if x]
            cn = TEAMS_ZH.get(tm.get("displayName", ""))
            if cn:
                alias.append(cn)
            sides.append(list(dict.fromkeys(alias)))
        try:
            su = http_json(f"{ESPN}/summary?event={e['id']}", 25)
        except Exception:
            continue
        art = su.get("article") or {}
        if not isinstance(art, dict):
            continue
        story = re.sub(r"<[^>]+>", " ", art.get("story") or "")
        story = re.sub(r"\s+", " ", story).strip()
        if not (art.get("headline") or story):
            continue
        # ESPN 的 source 有时是对象、有时是纯字符串，两种都兜住
        src = art.get("source")
        if isinstance(src, dict):
            source = src.get("description") or src.get("name") or "ESPN / AP"
        elif isinstance(src, str) and src.strip():
            source = src.strip()
        else:
            source = "ESPN / AP"
        out.append({
            "game": " vs ".join(teams),
            "headline": (art.get("headline") or "").strip()[:200],
            "description": (art.get("description") or "").strip()[:300],
            "story": story[:1200],
            "source": source,
            "sides": sides,
        })
    if not out:
        raise RuntimeError(f"{game_date} 没拉到任何赛后稿素材")
    return out, join_material(out)


def join_material(items: list[dict], mode: str = "game") -> str:
    """素材拼成给模型的文本。

    mode="news" 是休赛期用的：那时没有比赛，一条素材就是一篇文章，
    标题叫「新闻」而不是「比赛」，否则模型会照着模板编出比分。
    """
    def head(i: int, m: dict) -> str:
        if mode == "news":
            return f"【新闻{i+1}：{m.get('headline', '')}｜来源 {m['source']}】"
        return f"【比赛{i+1}：{m['game']}｜来源 {m['source']}】"

    return "\n\n".join(
        f"{head(i, m)}\n"
        f"标题：{m['headline']}\n导语：{m['description']}\n正文节选：{m['story']}"
        for i, m in enumerate(items))


# ---------------------------------------------------------------- 休赛期
# 12-10 用户定：休赛期不再讲「赛后稿」（那时根本没有比赛），改讲 ESPN 联盟新闻。
# 所以要先分清赛季内 / 休赛期，而且这个判断要能自己开始、自己结束。

OFF_GAP_DAYS = 7      # 连续 7 天没有一场 NBA 比赛，就按休赛期处理
NEWS_DETAIL = "https://now.core.api.espn.com/v1/sports/news/{}"


def days_since_last_game(today: date | None = None) -> int:
    """最近一场 NBA 比赛（含季前赛）距今多少天；今天有赛就是 0。

    不查赛季日历是有原因的：ESPN 的 season.endDate 是**名义**结束日
    （2026-27 赛季写 2027-06-26），总决赛提前结束它也不会改；下赛季的
    startDate 又要等到 9 月才建出来。拿它判休赛期会晚半个月才切换。
    直接看赛程最实在：
      · 赛季内任何一天，往前 1–2 天必有比赛；
      · 一年里最长的空档是全明星周末，5–6 天，所以阈值放到 7 天才不误判；
      · 季前赛一开打就有 events，休赛期自动结束，不用维护日期表。
    """
    t = today or bj_today()
    for back in range(0, 11):
        day = (t - timedelta(days=back)).isoformat()
        try:
            d = http_json(f"{ESPN}/scoreboard?dates={day.replace('-', '')}", 20)
        except Exception:
            continue
        if d.get("events"):
            return back
    return 99


def offseason_now(today: date | None = None) -> bool:
    """今天算不算休赛期（连续 7 天没有任何比赛）。"""
    return days_since_last_game(today) >= OFF_GAP_DAYS


def collect_news_material(limit: int = 6) -> tuple[list[dict], str]:
    """休赛期素材：ESPN 的联盟新闻，不是赛后稿。

    site.api 的 /news 只给标题和导语（100 多字），摘不出能讲的英文原句，
    正文得再拉一篇文章一个请求（now.core 那个接口才带 story 字段）。
    只认 Story / Recap：Preview 是赛前前瞻，休赛期本来也没有。
    """
    feed = http_json(f"{ESPN}/news?limit=60", 25)
    arts = [a for a in (feed.get("articles") or [])
            if str(a.get("type") or "") in ("Story", "Recap")
            and not a.get("premium")]
    out: list[dict] = []
    for a in arts:
        if len(out) >= limit:
            break
        try:
            j = http_json(NEWS_DETAIL.format(a["id"]), 25)
        except Exception:
            continue
        h = (j.get("headlines") or [{}])[0]
        story = re.sub(r"<[^>]+>", " ", str(h.get("story") or ""))
        story = re.sub(r"\s+", " ", story).strip()
        headline = str(h.get("headline") or a.get("headline") or "").strip()
        if len(story) < 400 or not headline:
            continue
        out.append({
            "game": headline,
            "headline": headline[:200],
            "description": str(h.get("description") or a.get("description") or "")[:300],
            "story": story[:1800],
            "source": "ESPN",
            "sides": [],
            "kind": "news",
        })
    if not out:
        raise RuntimeError("休赛期没拉到任何联盟新闻素材")
    return out, join_material(out, mode="news")


def title_overlap(a: str, b: str) -> bool:
    """两条标题是不是同一篇（休赛期避开文摘用）。

    没有球队名可以对撞了，只能比实词：取 4 个字母以上的词，交集占较短那条
    的六成以上就算同一篇。低于这个线的基本是「都提到 LeBron」这类巧合。
    """
    wa = {w for w in re.findall(r"[a-z0-9']{4,}", str(a).lower())}
    wb = {w for w in re.findall(r"[a-z0-9']{4,}", str(b).lower())}
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.6


def latest_digest() -> dict:
    """最近一期 ESPN 文摘的稿件（按文件名序号取最后一期）。"""
    files = sorted(SAMPLES.glob("ESPN文摘-*.json"))
    if not files:
        return {}
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return {}


def has_alias(alias: str, text: str) -> bool:
    if not alias:
        return False
    if alias.isascii():
        return bool(re.search(rf"\b{re.escape(alias)}\b", text))
    return alias in text              # 热火 / 奇才 这类中文队名直接子串


def digest_hit(sides: list[list[str]], blob: str, title: str) -> str:
    """这场球文摘是不是已经写过了。

    文摘 07:30 就出，英语 15:40 才出；撞同一场比赛，读者一天会看到两遍
    同样的比分和人物。只避让**同一场比赛**，不避让球队本身。

    判定要两队同时出现才算——生涯回顾稿里常顺带提一句别的队（克莱那篇就
    提到了骑士、勇士），只看单队会误伤。只有一队出现时，必须出现在标题里。
    """
    matched = [next((a for a in side if has_alias(a, blob)), "") for side in sides]
    if len(sides) >= 2 and all(matched):
        return matched[0]
    for side in sides:
        for a in side:
            if has_alias(a, title):
                return a
    return ""


def past_words() -> list[str]:
    out = []
    for p in sorted(SAMPLES.glob("每日英语-*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("word"):
            out.append(f"{p.stem} {d['word']}（{d.get('date', '')}）")
    return out


def next_no() -> int:
    nums = [int(re.search(r"(\d+)$", p.stem).group(1))
            for p in SAMPLES.glob("每日英语-*.json")
            if re.search(r"(\d+)$", p.stem)]
    return max(nums, default=0) + 1


def set_output(key: str, value: str) -> None:
    """云端 workflow 靠这个决定要不要往下走（本机跑时没有这个文件，忽略）。"""
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def done_for(game_date: str) -> bool:
    """这个比赛日的新闻稿出没出。词库期不算「用掉了这一天」。

    云端每天跑，休赛日 pick_game_date 会回退到前几天，不挡就会把昨天那期
    再写一遍，所以必须有这个判断。

    12-10 用户发现的问题：014 期走的是词库（当天只有 1 篇素材，旧阈值 2 篇
    把它拦下了），但它照样把 2026-12-08 这个比赛日写进了 date。第二天早上
    6 点轮到这一天时，done_for 直接返回 True，白空转一天 —— 而那天的比赛
    素材其实一篇都没被用过。所以分两种：
      · 这一天有新闻期 → 已出，退出；
      · 只有词库期 → 允许次日再试一次（同一天已经试过的靠 generated_at
        的北京日期挡住，不会一天反复重试）；
      · 重试又失败时，emit_lexicon 看到同一天已有期会收手，不会挂出第二期。
    """
    lex_at = ""
    for p in sorted(SAMPLES.glob("每日英语-*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(d.get("date", ""))[:10] != game_date:
            continue
        if str(d.get("mode") or "") != "lexicon":
            return True
        lex_at = str(d.get("generated_at") or "")
    if not lex_at:
        return False
    # 只给最近三天的词库期一次重试机会：休赛期 pick_game_date 会连着几天
    # 指向同一场旧比赛，不加这个限制就会天天重试、天天白跑一遍网络。
    days = (bj_today() - datetime.strptime(game_date, "%Y-%m-%d").date()).days
    if days > 3:
        return True
    return lex_at[:10] == bj_today().isoformat()


def news_today() -> str:
    """今天（北京）是不是已经出过一期新闻稿。返回那一期的文件名，没有就空串。

    12-10 加：一天一期是栏目底线。12-10 就因为「早档被 schedule 吞掉、下午
    才补」这件事，一天挂出了两期（015 补 12-07、016 补 12-08），栏目列表里
    出现两个相同的日期。补稿该补哪一天由 watchdog.morning_day() 算准，
    这里只兜最后一道：今天已经发过新闻稿就不再发第二期（词库期不算，
    它只是占位，补出真新闻照样可以替换掉当天的空档）。
    """
    today = bj_today().isoformat()
    for p in sorted(SAMPLES.glob("每日英语-*.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(d.get("mode") or "") == "lexicon":
            continue
        if str(d.get("generated_at") or "")[:10] == today:
            return p.name
    return ""


# ---------------------------------------------------------------- 词库（不依赖新闻）

def past_word_set() -> set[str]:
    """已经讲过的词条集合。词库选题靠它避开重复（和 past_words 同源，只是给集合）。"""
    s: set[str] = set()
    for p in sorted(SAMPLES.glob("每日英语-*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        w = str(d.get("word") or "").strip().lower()
        if w:
            s.add(w)
    return s


def load_lexicon() -> list[dict]:
    try:
        return json.loads(LEXICON.read_text(encoding="utf-8")).get("items") or []
    except Exception as e:
        print(f"  词库读不出来：{e}")
        return []


def last_lexicon_theme() -> str:
    """最近一期词库期讲的是哪一类，用来避免连着好几天都讲动作类。"""
    for p in sorted(SAMPLES.glob("每日英语-*.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("mode") == "lexicon":
            return str(d.get("theme") or "")
    return ""


def pick_lexicon(done: set[str], no: int = 0) -> dict | None:
    """按词库顺序取一条没讲过的；有 50 条够用两个月，顺序上让主题穿插。

    12-05 用户定：当天素材不足 2 篇、或新闻稿校验没过时自动退到词库。
    选题只认「这个词没讲过」，不看新闻，所以休赛日照样能出一期。
    第二轮起优先换主题（动作 / 战术 / 解说腔 / 判罚 / 数据），别连着讲同类。
    """
    items = load_lexicon()
    if not items:
        return None
    fresh = [it for it in items
             if str(it.get("word") or "").strip().lower() not in done]
    if fresh:
        # 主题轮转：上一期讲「动作」，这期就从下一类里挑，五类转一圈再回来。
        # 数组是按主题分块排的，不轮转会连着十几天都在讲动作类。
        # 固定顺序（动作→战术→解说腔→判罚→数据），别按数组首次出现排，
        # 否则前 16 条混排会让顺序变成随机的。
        taxo = ["动作", "战术", "解说腔", "失误与判罚", "数据"]
        have = {str(it.get("theme") or "") for it in fresh}
        order = [t for t in taxo if t in have] + sorted(have - set(taxo) - {""})
        prev = last_lexicon_theme()
        if prev in order:
            start = (order.index(prev) + 1) % len(order)
            order = order[start:] + order[:start]
        for t in order:
            for it in fresh:
                if str(it.get("theme") or "") == t:
                    return it
        return fresh[0]
    return items[no % len(items)]


# 词库期正文不写「今天 / 今晚 / 昨天」这类相对时间（12-11 用户要求）。
# 原因：词库期常被当成补位稿用，`date` 存的是**出稿当天**而不是比赛日，
# 页面却会长期留在归档和「全部词条索引」里；正文写「今天」，隔一天再点开
# 就不知道指哪天，也会让「这一期讲的是某天的球」这种误读成立。
# 换成不指向具体日期的说法，词条就能在任何一天读。
_RELTIME_CN = [
    ("今天上午", "那场球的上半场"),
    ("今天晚上", "这个晚上"),
    ("今天", "如今"),
    ("今日", "如今"),
    ("今晚", "这一场"),
    ("昨晚", "前一晚"),
    ("昨天", "前一天"),
    ("明天", "之后"),
    ("本周", "这一周"),
    ("上周", "前一周"),
    ("前天", "前两天"),
]
# 英文例句里出现这些词，中文译文必然带「今晚/今天」，一并盯住（只告警，
# 不自动改英文——英文句子改一个字就可能不通，留给人工改源数据）。
_RELTIME_EN = re.compile(r"\b(tonight|today|yesterday|tomorrow|last night|this week)\b", re.I)


def scrub_reltime(d: dict) -> tuple[dict, list[str], list[str]]:
    """把词库期正文里的相对时间换成中性说法，返回 (改后的 d, 中文命中, 英文命中)。

    只扫会进正文的中文字段，`en`（英文例句本体）不动。
    """
    cn_hits: list[str] = []

    def fix_text(s: str) -> str:
        for a, b in _RELTIME_CN:
            if a in s:
                cn_hits.append(a)
                s = s.replace(a, b)
        return s

    def fix_value(v):
        if isinstance(v, str):
            return fix_text(v)
        if isinstance(v, list):
            return [fix_value(x) for x in v]
        if isinstance(v, dict):
            return {k: (x if k == "en" else fix_value(x)) for k, x in v.items()}
        return v

    fields = ("title", "summary", "context_lead", "context_bullets", "context_close",
              "cn_link", "sec_cn", "meaning", "why_title", "why", "examples",
              "takeaway", "quote_source", "source_note", "closing")
    for k in fields:
        if k in d:
            d[k] = fix_value(d[k])
    en_hits = [m.group(0) for m in _RELTIME_EN.finditer(
        " ".join([str(d.get("quote") or "")]
                 + [str(e.get("en") or "") for e in (d.get("examples") or [])
                    if isinstance(e, dict)]))]
    return d, cn_hits, en_hits


def lexicon_entry(no: int, game_date: str, item: dict, words: list[str]) -> dict:
    """把一条词库条目填成 daily_english.py 认的 schema。

    新闻期的「原句」在这里换成词库自写例句（不引赛事原文），
    所以 other_quotes / contrast / extra 全空，渲染脚本会跳过这些块。
    """
    dt = datetime.strptime(game_date, "%Y-%m-%d")
    label = f"{dt.year} 年 {dt.month} 月 {dt.day} 日"
    origin = [str(x) for x in (item.get("origin") or []) if str(x).strip()]
    ex = [e for e in (item.get("examples") or []) if isinstance(e, dict) and e.get("en")]
    d = {
        "no": no,
        "date": game_date,
        "date_label": f"{label} · 词库",
        "mode": "lexicon",
        "word": item["word"],
        # 记下主题，下一期好换类（动作 / 战术 / 解说腔 / 判罚 / 数据）
        "theme": item.get("theme", ""),
        "title": f'{item["word"]}：{item["cn"]}',
        "summary": item.get("summary", ""),
        "context_lead": origin[0] if origin else "",
        "context_bullets": origin[1:],
        "context_close": item.get("scene", ""),
        # 12-05 用户要求：词库期多讲一段「中文里怎么叫它」——台湾读音、
        # 香港叫法、两岸译名分歧。新闻期没有这个字段，渲染整块跳过。
        "cn_link": [str(x) for x in (item.get("cn_link") or []) if str(x).strip()],
        "sec_cn": item.get("sec_cn", "中文里怎么叫它"),
        "quote": ex[0]["en"] if ex else "",
        "quote_source": "词库例句（一球不落自写，非赛事原文）",
        "other_quotes": [],
        "meaning": item.get("meaning", ""),
        "contrast_intro": "",
        "contrast": [],
        "extra": [],
        "why_title": item.get("why_title", ""),
        "why": [str(item["note"])] if item.get("note") else [],
        "examples": ex[1:] if len(ex) > 1 else ex,
        "takeaway": item.get("takeaway", ""),
        "closing": "下一期换一个词。",
        "source_note": "词库条目、释义与例句均为原创讲解，不引用赛事原文。",
        "disclaimer": "本文内容基于公开篮球资料独立撰写，与 NBA 及任何转播平台无关联。",
        "generated_at": datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "_words_history": words + [f"{no:03d} {item['word']}（{game_date}）"],
    }
    # 12-11：词库期正文不带日期锚点（这一期可能是补位稿，date 是出稿当天，
    # 页面却会长期留在归档里）。中文自动换成中性说法，英文例句只告警。
    d, cn_hits, en_hits = scrub_reltime(d)
    if cn_hits:
        print(f"  ⚠ 词库正文含相对时间，已换成中性说法：{'、'.join(sorted(set(cn_hits)))}")
    if en_hits:
        print(f"  ⚠ 词库英文例句含相对时间（译文会带「今晚/今天」，建议改源数据）："
              f"{'、'.join(sorted(set(en_hits)))}")
    return d


def issue_today() -> str:
    """今天（北京）是不是已经出过任何一期（新闻期或词库期）。返回文件名，没有就空串。

    12-11 用户定「每天早上固定补，如果出了就绕开补其他内容，保证每天都有内容」，
    补位前先用它判断：今天已经有东西了就不再补，免得一天挂两期。
    """
    today = bj_today().isoformat()
    for p in sorted(SAMPLES.glob("每日英语-*.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(d.get("generated_at") or "")[:10] == today:
            return p.name
    return ""


def morning_game_date() -> str | None:
    """早上 6 点档**该出的那个比赛日**：北京今天-2 起，往前找最近一个全部终场的。

    口径来自时区：北京 D 06:07 ＝ 美东 D-1 17:07，D-1 那天的比赛（北京 D 上午
    才打）还没开打，所以早档能拿到的最近一批只能是 D-2。

    12-11 踩到的问题：schedule 把 06:07 拖到 19:29 才投递，那时「当前最近终场日」
    已经翻到 12-10，脚本就把本该 12-12 早上出的那批提前用掉了（017 期）。
    所以自动跑一律按这个口径取日，不看当前几点 —— 迟到只影响出稿时间，
    不影响取哪一批比赛。
    """
    start = bj_today() - timedelta(days=2)
    for back in range(0, 11):
        day = (start - timedelta(days=back)).isoformat()
        try:
            d = http_json(f"{ESPN}/scoreboard?dates={day.replace('-', '')}", 20)
        except Exception:
            continue
        evs = d.get("events") or []
        if evs and all(is_final(e) for e in evs):
            return day
    return None


def emit_lexicon(game_date: str, reason: str, force: bool = False,
                 placeholder: bool = False) -> None:
    """出词库期：写 JSON + 排版，和新闻期走同一个排版脚本。

    12-10 加 force：done_for 只给「词库期占着的那一天」一次次日重试机会，
    重试又失败就会走到这里。这时同一天已经有期了，再写一份就会一天挂两期，
    所以默认收手；人工用 --date 指定重出时传 force=True 才允许覆盖。
    """
    print(f"  {reason} → 改用词库")
    if not force:
        for p in sorted(SAMPLES.glob("每日英语-*.json"), reverse=True):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if str(d.get("date", ""))[:10] == game_date:
                print(f"  {game_date} 已经出过 {p.name}，本期不再重复出")
                set_output("generated", "false")
                return
    no = next_no()
    item = pick_lexicon(past_word_set(), no)
    if not item:
        print("  词库是空的，本期跳过")
        set_output("generated", "false")
        return
    words = past_words()
    print(f"  本期期号 {no:03d} ｜ 词库：{item['word']}（{item['cn']}）")
    d = lexicon_entry(no, game_date, item, words)
    if placeholder:
        # 空场日补位：date 存的是北京今天（不是比赛日），站点不做 +1 天换算
        d["placeholder"] = True
    dst = SAMPLES / f"每日英语-{no:03d}.json"
    dst.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[写入] {dst}")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "daily_english.py"), str(dst)],
                   cwd=ROOT, check=True)
    set_output("generated", "true")
    set_output("no", f"{no:03d}")
    set_output("word", str(d.get("word", "")))
    print(f"[完成] 每日篮球英语 {no:03d} 期（词库）已生成")


SYSTEM_PROMPT = """你是 NBA 报道的英语讲解编辑，为中文读者写「每日篮球英语」。铁律：
1. 英文原句（quote）必须逐字出自用户给的当日素材，不许改写、不许编造；
   quote_source 写清来源（ESPN / AP + 比赛，或休赛期的 ESPN 新闻标题）。
   赛季内的素材是「比赛赛后稿」，休赛期的素材是「联盟新闻」，两者都以用户给的为准。
2. 中文讲解、译文、例句全部自己写，不许整段翻译英文原句。
3. 优先挑熟词生义或固定搭配（例如 clinch a spot、hold off、shy of），
   别挑生僻词，别讲语法书上的基础义。
4. 每期最多引 1 句英文原句 + 少量短片段（other_quotes），短片段也必须出自素材。
5. 避开用户给出的「已讲词表」里的词，不要重复。
6. 输出严格 JSON，字段完全照用户给的模板，不多不少。JSON 外面不要任何解释文字。
7. 用简体中文，语气像跟球迷朋友聊天，不要媒体腔、不要 AI 味。
8. 事实必须与素材一致：伤停名单只写素材里 sidelined/out/inactive 的那几个人，
   不要把当场有得分、有数据的球员写成缺阵；不确定人名就不写。
9. 别硬译术语：three-point play 写「2+1」，and-one 写「2+1」，
   不要写「三分打」；efficiency、pace 这类词按中文篮球的说法写。
10. 球员中文名**只能**用下面给的「当日球员译名对照」，一个字母都不许自己音译：
   Sengun 是「申京」不是「森贡」，Jokic 是「约基奇」不是「约季奇」。
   对照里没有的球员就不写名字，或写英文全名，绝不猜中文写法。
11. 休赛期（素材是新闻、不是赛后稿，标题写「休赛期」）额外三条：
   不许编造任何比分、技术统计、场上回合和出场阵容；只写素材里明说的事实，
   比如交易、签约、伤病、排名、奖项、言论；不确定的数字直接不写。"""


def names_in_material(material: str, limit: int = 40) -> list[tuple[str, str]]:
    """素材里出现过的球员，按首次出场顺序排，当 prompt 的「译名对照」。

    12-07 踩的坑：模型按 Şengün 自己音译成「森贡」，而表里是「申京」。
    模型手里没有译名表就只能瞎猜，先把当天涉及的人摊给它看，错误率会低很多；
    剩下漏网的由 check_cn_names 拦。
    """
    hits = []
    for en, zh in PLAYERS_ZH.items():
        if len(en.split()) < 2:      # 只认全名，姓氏单独匹配会把别的球员带进来
            continue
        m = re.search(rf"\b{re.escape(en)}\b", material, re.I)
        if m:
            # 用素材里的原始大小写（Alperen Sengun），小写键名给模型看太别扭
            hits.append((m.start(), m.group(0), zh))
    hits.sort()
    return [(en, zh) for _, en, zh in hits[:limit]]


def build_prompt(game_date: str, material: str, words: list[str], no: int,
                 avoid: str = "", mode: str = "game") -> str:
    # Windows 的 strftime 不支持 %-m / %-d（GNU 扩展），手工拼中文日期
    dt = datetime.strptime(game_date, "%Y-%m-%d")
    label = f"{dt.year} 年 {dt.month} 月 {dt.day} 日"
    avoid_line = f"\n=== 与今天其他栏目错开 ===\n{avoid}\n" if avoid else ""
    pairs = names_in_material(material)
    name_line = "；".join(f"{en} = {zh}" for en, zh in pairs) if pairs else "（无）"
    # 休赛期只有一处要换：素材是新闻不是比赛，标题和引导语不能叫「比赛日」
    news = mode == "news"
    when_line = (f"日期：{game_date}（{label}，休赛期，最近没有比赛）" if news
                 else f"比赛日：{game_date}（{label}）")
    mat_title = ("=== 当日 ESPN 联盟新闻素材（英文原句只能从这里逐字摘）===" if news
                 else "=== 当日 ESPN 赛后稿素材（英文原句只能从这里逐字摘）===")
    date_label = f"{label} · 休赛期" if news else f"{label}比赛日"
    lead_hint = ("2-3 句中文交代这条新闻的背景（谁、什么事、为什么现在提）" if news
                 else "2-3 句中文串起当天比赛背景")
    qs_hint = (f"ESPN，<新闻标题>（{game_date}）" if news
               else f"ESPN / AP，<主队 vs 客队>赛后稿（{game_date}）")
    note = (f"原句引自 {game_date} ESPN 新闻报道，仅作语言讲解引用，出处已标明；"
            f"中文讲解、译文与例句均为原创。" if news
            else f"原句引自 {game_date} ESPN / AP 赛后报道，仅作语言讲解引用，"
                 f"出处已标明；中文讲解、译文与例句均为原创。")
    return f"""{when_line}
本期期号：{no:03d}
{avoid_line}
=== 当天球员译名对照（中文提到这些人时只能用右边的写法）===
{name_line}

{mat_title}
{material}

=== 已讲词表（严禁重复）===
{chr(10).join(words) if words else '（无）'}

=== 输出 JSON 模板（照抄结构，字段一个不少）===
{{
  "no": {no},
  "date": "{game_date}",
  "date_label": "{date_label}",
  "word": "本期词条（英文小写）",
  "title": "≤20 字中文标题",
  "summary": "一句话说这个词",
  "context_lead": "{lead_hint}",
  "context_bullets": ["素材里对应的事实1（中文）", "事实2", "事实3"],
  "context_close": "1 句中文引出本期词",
  "quote": "从上面素材逐字摘的英文原句",
  "quote_source": "{qs_hint}",
  "other_quotes": [{{"en": "素材里的短片段", "cn": "中文解释"}}],
  "meaning": "**词 + 常见搭配** = 中文意思。",
  "contrast_intro": "一句话引入",
  "contrast": [{{"usage": "搭配1", "cn": "中文", "example": "英文例句 + 中文译文"}}, {{"usage": "搭配2", "cn": "中文", "example": "英文例句 + 中文译文"}}],
  "extra": ["补充1", "补充2"],
  "why_title": "为什么不用某个近义词",
  "why": ["原因1", "原因2", "原因3"],
  "examples": [{{"tag": "赛场", "en": "英文例句", "cn": "中文译文"}}, {{"tag": "日常", "en": "英文例句", "cn": "中文译文"}}, {{"tag": "易混", "en": "英文例句", "cn": "中文译文"}}],
  "takeaway": "**一句话记住**",
  "closing": "明天见。",
  "source_note": "{note}",
  "disclaimer": "本文内容基于公开赛事资料独立撰写，与 NBA 及任何转播平台无关联。"
}}

只输出 JSON，不要 markdown 代码块标记。"""


def call_deepseek(prompt: str, key: str) -> str:
    """按 MODELS 顺序试；某个模型名不认（400/404）就换下一个。

    输出上限分档：一期 JSON 动辄 3000+ token，卡在 3500 会被拦腰截断，
    解析报「Unterminated string」。所以给 8000，撞到 finish_reason=length
    就翻倍重试，最多到 16000。
    """
    last_err: Exception | None = None
    for model in MODELS:
        cap = 8000
        for attempt in range(3):
            body = json.dumps({
                "model": model,
                "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                             {"role": "user", "content": prompt}],
                "temperature": 0.5,
                "max_tokens": cap,
                "response_format": {"type": "json_object"},
            }).encode("utf-8")
            req = urllib.request.Request(API_URL, data=body, headers={
                "Authorization": f"Bearer {key}", "Content-Type": "application/json",
                "User-Agent": "english-auto/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=240) as f:
                    d = json.load(f)
                ch = d["choices"][0]
                txt = (ch.get("message") or {}).get("content") or ""
                used = (d.get("usage") or {}).get("completion_tokens")
                if ch.get("finish_reason") == "length":
                    raise RuntimeError(f"输出被截断（max_tokens={cap}，已用 {used}）")
                if not txt.strip():
                    raise RuntimeError("模型返回空内容")
                print(f"  模型：{model}｜输出 {used} tokens")
                return txt
            except Exception as e:
                last_err = e
                print(f"  {model} 第 {attempt+1}/3 次失败：{e}")
                if attempt == 2:
                    break
                cap = min(cap * 2, 16000)
                time.sleep(4 * (attempt + 1))
    raise RuntimeError(f"DeepSeek 调用失败：{last_err}")


def parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    # 模型偶尔在 JSON 前后多写一句客套话，取第一个 { 到最后一个 } 之间
    i, j = text.find("{"), text.rfind("}")
    if i > 0 or (j >= 0 and j < len(text) - 1):
        if 0 <= i < j:
            text = text[i:j + 1]
    return json.loads(text)


def normalize_quote(s: str) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    return s.rstrip(".")


# 这些字段是英文原文或出处，绝不能被替换（换了原句就校验不过、也不再逐字引用）
KEEP_EN_KEYS = {"quote", "en", "example", "source_note", "disclaimer",
                "quote_source", "word", "source_title", "source_url", "source_byline"}


# 名字后缀不参与姓氏判断：「brandon boston jr.」的姓是 boston，不是 jr.
_SUFFIX = {"jr", "sr", "ii", "iii", "iv", "v"}


def _name_maps() -> tuple[dict, dict]:
    full, surname = {}, {}
    for en, zh in PLAYERS_ZH.items():
        full[en] = zh
        parts = [p for p in en.split() if p.strip(".") not in _SUFFIX]
        if len(parts) >= 2:
            surname.setdefault(parts[-1], set()).add(zh.split("·")[-1])
    # 简称单独一轮（在 fix 里按大小写规则处理），这里只保证全名优先
    return full, {k: v.pop() for k, v in surname.items() if len(v) == 1}


def localize_names(obj):
    """中文段落里的球员名统一成译名表的标准写法。

    12-07 用户发现「森贡 35 分 13 篮板」，而表里是「申京」。原来的实现只做
    英文 → 中文，模型自己音译成中文时它压根碰不到，所以补三层：

    1. 英文名 → 中文（Avdija → 阿夫迪亚）：模型写中文时爱抄素材里的英文原名；
    2. 「中文（English Name）」：括号里的英文能查表就以表为准，模型按 prompt
       写成「森贡（Alperen Sengun）」时也会被纠正成「申京」；
    3. 别名表 `_alias`：已经踩过的自造译名直接归一（森贡 → 申京）。
    """
    full, surname = _name_maps()

    def fix(text: str) -> str:
        def paren(m):
            zh, en = m.group(1), m.group(2).strip()
            hit = full.get(en.lower()) or surname.get(en.lower())
            if not hit:
                return f"{zh}（{en}）"
            # 「森贡（Alperen Sengun）35 分」换完会连成一串，后面不是标点就补个空格
            tail = m.string[m.end():m.end() + 1]
            return hit if (not tail or re.match(r"[\s，。、；：！？）」』】]", tail)) else hit + " "

        text = re.sub(
            r"([\u4e00-\u9fa5·]{2,8})\s*[（(]\s*([A-Za-z][A-Za-z.'\-\s]{1,40})\s*[）)]",
            paren, text)
        # 用字母边界而不是 \b：`brandon boston jr.` 以点结尾，\b 在点后要求下一个
        # 字符是词字符（点后是空格）→ 全名永远匹配不上，只剩姓氏被换成「波士顿 Jr.」。
        def sub(t: str, key: str, zh: str, flags: int = re.I) -> str:
            def repl(m):
                # 前后跳过空格，任一侧紧邻拉丁字母/撇号，说明它在英文短语里，别动。
                # 「标题里 spoils LeBron's 28 是新闻标题式省略」——这句在讲英文原标题，
                # 换成人名就变成「spoils 詹姆斯's」，读都读不通。
                for idx, step in ((m.start() - 1, -1), (m.end(), 1)):
                    j = idx
                    while 0 <= j < len(t) and t[j] == " ":
                        j += step
                    if 0 <= j < len(t) and re.match(r"[A-Za-z']", t[j]):
                        return m.group(0)
                return zh
            return re.sub(rf"(?<![A-Za-z]){re.escape(key)}(?![A-Za-z])", repl, t, flags=flags)

        for en, zh in full.items():
            text = sub(text, en, zh)
        for en, zh in NAME_NICK.items():
            if en in NAME_NICK_UPPER:
                text = sub(text, en.upper(), zh, flags=0)
            else:
                text = sub(text, en, zh)
        for sn, zh in surname.items():
            text = sub(text, sn, zh)
        # 长的先换，否则「阿苏尔」会先把「阿苏尔·汤普森」拆掉
        for bad, good in sorted(NAME_ALIAS.items(), key=lambda x: -len(x[0])):
            text = text.replace(bad, good)
        # 替换后可能出现「申京（申京）」，把重复的括号去掉
        text = re.sub(r"([\u4e00-\u9fa5·]{2,8})\s*[（(]\s*\1\s*[）)]", r"\1", text)
        return text

    def walk(o):
        if isinstance(o, dict):
            return {k: (v if k in KEEP_EN_KEYS else walk(v)) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x) for x in o]
        # 纯中文也要过（别名归一就发生在纯中文里），英文原文段落已按 KEEP_EN_KEYS 排除
        if isinstance(o, str) and re.search(r"[\u4e00-\u9fa5]", o):
            return fix(o)
        return o

    return walk(obj)


# 数据句里「名字 + N 分」的两种写法。模型自造的中文译名只会在这里暴露，
# 因为它压根没写英文名，localize_names 查不到、也替不掉。
# 前置锚点必须是标点或句首（「，森贡 35 分」），不能是空格——
# 「Wiggins 全场 18 分」里的「全场」前面就是空格，光看「XX N 分」会全是误报。
# 尾字是时间/虚词的一律跳过（「第二节轰下 40 分」「半场落后 8 分」）。
# 「拿」也算虚词位：12-08 实证「锡安拿 29 分 9 篮板」被 lazy 匹配吃成名字
# 「锡安拿」，整期新闻稿判成自造译名而降级词库。
# 「先 / 连 / 费」是拿历史稿回归跑出来的同族误报：「领先 18 分」「一度领先
# 18 分」「爵士连得 16 分」「浪费 18 分」都会把前半截当名字。这几个字都不作
# 中文译名的尾字，收进来不影响真正的人名。
_NAME_HEAD = r"(?:^|[，。；、：！？（）()「」『』])"
_NAME_BAD_TAIL = set(
    "了的是在也有都还又才更会能要把被让给对向从到和与并而但却已将时中下来去"
    "节场度后前末首整全差那这他她它们个次轮分秒半就为因以拿先连费")
# 名字用 lazy 匹配，让「穆雷狂砍 39 分」里的「狂砍」归到动词组，别被吃进名字
_NAME_SAY = r"(?:狂砍|砍下|砍|拿下|拿到|得到|得|轰下|轰|收获|独得|贡献|攻下|进账|又添|再添)"
_NAME_NUM = re.compile(
    _NAME_HEAD + r"([\u4e00-\u9fa5]{2,4}?)\s*" + _NAME_SAY + r"?\s*(\d{1,2})\s*分")
_NAME_VERB = re.compile(
    _NAME_HEAD + r"([\u4e00-\u9fa5]{2,4}?)\s*" + _NAME_SAY + r"\s*(\d{1,2})\s*分")


def check_cn_names(d: dict) -> list[tuple[str, str]]:
    """找中文段落里「名字 + N 分」的写法，比对译名表，表里没有就是自造的。

    12-07 实证：译名表有「申京」，模型却写「森贡 35 分」——它按 Şengün 自己
    音译，没抄表里的写法。localize_names 只能改「英文名」和别名表里登记过的
    错译，全新的错译得靠这道检查拦住，再往别名表补一条。

    返回 [(可疑名字, 上下文)]，空列表即通过。
    """
    std = set(PLAYERS_ZH.values())
    standard = std | {p for cn in std for p in re.split(r"[·・]", cn) if p}

    def known(nm: str) -> bool:
        # 「小瓦格纳」是「瓦格纳」加了前缀，「戴维斯」是「安东尼·戴维斯」的姓
        return nm in standard or any(
            len(nm) >= L and nm[-L:] in standard for L in (4, 3, 2))

    hits: list[tuple[str, str]] = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k not in KEEP_EN_KEYS and k != "quote_source":
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)
        elif isinstance(o, str):
            for m in [*_NAME_NUM.finditer(o), *_NAME_VERB.finditer(o)]:
                nm = m.group(1)
                if nm[-1] in _NAME_BAD_TAIL or known(nm):
                    continue
                hits.append((nm, o[max(0, m.start() - 10):m.end() + 6].strip()))

    walk(d)
    return hits


def repair_cn_names(d: dict, materials: str) -> list[tuple[str, str]]:
    """按素材把可疑中文名就地回填，能修就不降级（12-09 用户定）。

    用户原话：「如果匹配不了人名库，就直接用英文」。落地成两步：
    · 用「名字 + N 分」里的那个 N，去素材里找同一句。该句里**恰好只出现一个**
      球员名时才动手：表里有就换成标准中文（森贡 → 申京），表里没有就换成
      素材里的英文原名（读者至少能对上原文）。
    · 对不上（同句出现多人、素材里没有这个分数）就原样留着——宁可正文里
      出现一个英文名或一个生僻译名，也不把整期退成词库。

    为什么要求「恰好一个」：一场比赛两个 35 分是有的，随便挑一个就是换错人，
    比留着可疑写法更糟。

    返回 [(原名, 换成什么)]，空列表表示没有命中或一处都没改成。
    """
    hits = check_cn_names(d)
    if not hits:
        return []
    full, surname = _name_maps()
    en_names = sorted(full, key=len, reverse=True)   # 长名优先，别让 Green 抢了 Jalen Green
    sents = [s for s in re.split(r"(?<=[。！？\n])", materials or "") if s.strip()]

    def who(num: str) -> str | None:
        """素材里这个分数是谁拿的；同句多人就放弃。"""
        for s in sents:
            ls = s.lower()
            if not re.search(rf"(?<![0-9]){num}(?![0-9])", ls):
                continue
            found: list[str] = []
            for en in en_names:
                if en in ls and en not in found:
                    found.append(en)
            if not found:
                for sur in surname:
                    if re.search(rf"(?<![a-z]){sur}(?![a-z])", ls):
                        found.append(sur)
            if len(set(found)) == 1:
                key = found[0]
                return full.get(key) or surname.get(key)
            if len(set(found)) > 1:
                return None
            # 表里压根没这个人：按用户 12-09 的说法「匹配不了人名库就直接用英文」，
            # 抓句中的英文姓名（连续 2–3 个大写词）当原文；队名先剔掉，
            # 只认唯一一个，抓不准（含队名、多个候选）就放弃。
            cand = {
                x for x in re.findall(r"\b[A-Z][a-z'’.-]+(?:\s+[A-Z][a-z'’.-]+){1,2}\b", s)
                if x.lower() not in TEAM_EN}
            if len(cand) == 1:
                return cand.pop()
        return None

    def walk(o, nm: str, to: str) -> None:
        if isinstance(o, dict):
            for k, v in list(o.items()):
                if k in KEEP_EN_KEYS or k == "quote_source":
                    continue
                if isinstance(v, str):
                    o[k] = v.replace(nm, to)
                else:
                    walk(v, nm, to)
        elif isinstance(o, list):
            for i, x in enumerate(o):
                if isinstance(x, str):
                    o[i] = x.replace(nm, to)
                else:
                    walk(x, nm, to)

    changed: list[tuple[str, str]] = []
    for nm, ctx in hits:
        m = re.search(r"(\d{1,2})\s*分", ctx)
        if not m:
            continue
        to = who(m.group(1))
        if not to or to == nm:
            continue
        walk(d, nm, to)
        changed.append((nm, to))
        print(f"  译名回填：{nm} → {to}")
    return changed


def validate(d: dict, materials: str, words: list[str]) -> None:
    required = ["no", "date", "date_label", "word", "title", "summary",
                "context_lead", "context_bullets", "context_close", "quote",
                "quote_source", "meaning", "contrast_intro", "contrast", "extra",
                "why_title", "why", "examples", "takeaway", "closing",
                "source_note", "disclaimer"]
    missing = [k for k in required if k not in d]
    if missing:
        raise RuntimeError(f"JSON 缺字段：{missing}")
    quote = normalize_quote(d["quote"])
    if len(quote) < 25:
        raise RuntimeError("英文原句太短，可能没引对")
    hay = normalize_quote(materials)
    if quote.lower() not in hay.lower():
        raise RuntimeError(
            f"英文原句没在当日素材里逐字找到，拒绝发布：{d['quote'][:80]}")
    word = str(d["word"]).lower().strip()
    for w in words:
        if re.search(rf"\b{re.escape(word)}\b", w, re.I):
            raise RuntimeError(f"词条 {word} 与已讲词重复：{w}")
    # 12-06 云端踩过：模型漏写例句的中文译文，校验放过去、排版崩了，
    # 稿子写好了却没发出去。结构问题必须在落盘前拦下（会降级改讲词库）。
    exs = d.get("examples")
    if not isinstance(exs, list) or not exs:
        raise RuntimeError("配套例句为空")
    for i, e in enumerate(exs, 1):
        if not isinstance(e, dict):
            raise RuntimeError(f"第 {i} 条例句不是对象")
        if not str(e.get("en") or "").strip():
            raise RuntimeError(f"第 {i} 条例句没有英文")
        if not str(e.get("cn") or "").strip():
            raise RuntimeError(f"第 {i} 条例句缺中文译文")
    # 12-07 用户发现「森贡」：译名表里是「申京」，模型自己音译的。这种错
    # 读者一眼就看出来，而且模型下次还会换个写法，只能拦下来再补别名表。
    # 12-09 起改成先回填再判：能按素材改成标准译名（或英文原名）就照发，
    # 一处都改不动才降级词库——不为一个名字丢掉整期新闻稿。
    sus = check_cn_names(d)
    if sus:
        repair_cn_names(d, materials)
        sus = check_cn_names(d)
    if sus:
        detail = "、".join(f"{nm}（…{ctx}…）" for nm, ctx in sus[:4])
        raise RuntimeError(
            f"球员中文名不在译名表里、也没法按素材回填：{detail}"
            f" → 确认正确译名后加进 scripts/players_zh.json 的 _alias 段")
    print(f"  校验通过：原句逐字命中素材、词条 {word} 未重复、"
          f"{len(exs)} 条例句结构完整、中文球员名合表")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="指定比赛日 YYYY-MM-DD，默认最近一个终场日")
    ap.add_argument("--dry-run", action="store_true", help="只拉素材和写 prompt，不调 API")
    ap.add_argument("--no-wait", action="store_true",
                    help="当天没全终场也不等（本机手动跑时用，省时间）")
    ap.add_argument("--lexicon", action="store_true",
                    help="强制出词库期（不调模型，跳过新闻素材）")
    ap.add_argument("--force", action="store_true",
                    help="同一天已有稿也强制重出（人工重出用；云端跑永远不传）")
    ap.add_argument("--offseason", action="store_true",
                    help="强制按休赛期处理（讲联盟新闻；人工测试用）")
    args = ap.parse_args()

    # 赛季内 / 休赛期的分叉（12-10 用户定：休赛期改讲联盟新闻）。
    # 两条判据：① pick_game_date 近 9 天找不到比赛；② 虽然找到了旧比赛，
    # 但最近一场已在 7 天前 —— 这两种都算休赛期，素材换成 ESPN 联盟新闻。
    off = False
    if args.offseason:
        off = True
        game_date = args.date or bj_today().isoformat()
        print(f"手动指定休赛期：{game_date}")
    else:
        if args.date:
            game_date = pick_game_date(args.date, wait=not args.no_wait)
            print(f"比赛日：{game_date}")
        else:
            # 自动跑认「早档该出的那一期」，不看当前时刻：schedule 迟到十几小时
            # 再跑时，用「当前最近终场日」会把下一批比赛提前消费掉
            # （12-11 的 017 就是这么出的，本该 12-12 早上发）。
            game_date = morning_game_date()
            if game_date:
                print(f"比赛日：{game_date}（早档该出的那一期）")
        if not game_date:
            off = True
            game_date = bj_today().isoformat()
            print(f"休赛期（近 11 天没有全部终场的比赛），改讲联盟新闻，"
                  f"日期按北京今天 {game_date}")
        elif not args.date and offseason_now():
            off = True
            game_date = bj_today().isoformat()
            print(f"  连续 {days_since_last_game()} 天没有比赛 → 按休赛期处理（{game_date}）")

    # 指定日期＝人工要重出，跳过幂等判断；不指定（云端每天跑）就严格一日一期。
    if not args.date and not args.force and done_for(game_date):
        # 12-11 用户定：「早上固定补，如果出了就绕开补其他的内容，保证每天都有
        # 固定栏目内容出」。早档那期已经出过就不再空转，也不把下一批提前消费，
        # 改补一期词库占位（不占比赛日，第二天照常出新闻期）。
        have = issue_today()
        if have:
            print(f"  早档那期（{game_date}）已出，今天也已有 {have}，今天不再出稿")
            set_output("generated", "false")
            return
        print(f"  早档那期（{game_date}）已出，今天还没有内容 → 补一期词库占位")
        emit_lexicon(bj_today().isoformat(), "早档那期已出，补位",
                     force=args.force, placeholder=True)
        return
    if not args.date and not args.force:
        dup = news_today()
        if dup:
            print(f"  今天已经出过 {dup}（新闻期），一天只出一期，不再重复出稿")
            set_output("generated", "false")
            return

    if off:
        # 休赛期：素材是联盟新闻（没有比赛，也就没有赛后稿）
        try:
            materials_list, materials = collect_news_material()
        except Exception as e:
            print(f"  联盟新闻素材抓不到：{e}")
            emit_lexicon(game_date, "休赛期新闻素材抓不到", force=args.force)
            return
        print(f"  联盟新闻素材 {len(materials_list)} 篇 / {len(materials)} 字符")
    else:
        materials_list, materials = collect_material(game_date)
        print(f"  赛后稿素材 {len(materials_list)} 篇 / {len(materials)} 字符")

        # 12-05 用户定的节奏：新闻优先，素材不够才改讲词库。
        # 12-09 放宽：门槛从 2 篇降到 1 篇。实证那天只抓到 1 篇赛后稿（1616 字，
        # 足够写一期），却整期退成词库——「不足 2 篇」拦掉的是好素材，不是坏素材。
        # 「比赛日是 3 天前或更早」才算没新东西：改成早上 6 点出稿后，正常节奏就是
        # back=2（北京昨天上午结束的那批比赛），不能再用 back>1 判休赛。
        back = (bj_today() - datetime.strptime(game_date, "%Y-%m-%d").date()).days
        if args.lexicon or not materials_list or back > 3:
            why = ("手动指定词库" if args.lexicon
                   else "当天没抓到赛后稿" if not materials_list
                   else f"最近一场是 {back} 天前，没有新比赛")
            emit_lexicon(game_date, why, force=args.force)
            return

    # 和当天早上的文摘错开：赛季内判「同一场球」，休赛期判「同一篇报道」
    dg = latest_digest()
    dg_title = str(dg.get("source_title") or "").strip()
    avoid = ""
    if off:
        # 休赛期没有球队名可对撞，只能比标题：实词重合六成以上算同一篇
        if dg_title:
            keep = [m for m in materials_list
                    if not title_overlap(m["headline"], dg_title)]
            if keep and len(keep) < len(materials_list):
                materials_list = keep
                materials = join_material(keep, mode="news")
                avoid = (f"今天上午的 ESPN 文摘写的是《{dg_title}》。本期换一篇，"
                         f"别再讲同一件事，也别引用同一段原文。")
                print(f"  避开文摘：{dg_title}（还剩 {len(keep)} 篇可选）")
            elif not keep:
                avoid = (f"今天上午的 ESPN 文摘写的是《{dg_title}》，"
                         f"今天能用的新闻只有这一条。可以写，但要换个角度："
                         f"另挑一句英文原句、讲另一个词，别重复文摘讲过的事。")
                print(f"  只剩文摘写过的那条：{dg_title}，改成换角度写")
    else:
        # 标题里常常只有球员名（「Klay Thompson passes Ray Allen」），队名在正文里，
        # 所以把英文原段和中文解读一起拼进来对撞。
        dg_pairs = " ".join(f"{x.get('en', '')} {x.get('cn', '')}"
                            for x in (dg.get("pairs") or []) if isinstance(x, dict))
        dg_blob = " ".join([str(dg.get(k) or "")
                            for k in ("source_title", "title", "summary")] + [dg_pairs])
        hits = [(m, digest_hit(m["sides"], dg_blob, dg_title)) for m in materials_list]
        hits = [(m, t) for m, t in hits if t]
        if hits and dg_title:
            team = hits[0][1]
            if len(hits) < len(materials_list):
                drop = {id(m) for m, _ in hits}
                materials_list = [m for m in materials_list if id(m) not in drop]
                materials = join_material(materials_list)
                avoid = (f"今天上午的 ESPN 文摘写的是 {team} 那场"
                         f"（原标题：{dg_title}）。本期换一场写，不要再写这场比赛。")
                print(f"  避开文摘：{team}（还剩 {len(materials_list)} 场可选）")
            else:
                avoid = (f"今天上午的 ESPN 文摘也写了 {team} 那场"
                         f"（原标题：{dg_title}）。当天只剩这一场，可以写，"
                         f"但要换个角度：别重复文摘讲过的情节和镜头，"
                         f"另挑一句英文原句、讲另一个词。")
                print(f"  只剩文摘写过的那场：{team}，改成换角度写")
    words = past_words()
    no = next_no()
    print(f"  本期期号 {no:03d} ｜ 已讲词 {len(words)} 个")

    prompt = build_prompt(game_date, materials, words, no, avoid,
                          mode="news" if off else "game")
    if args.dry_run:
        out = ROOT / ".workbuddy" / "tmp" / "english_prompt.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(prompt, encoding="utf-8")
        print(f"  dry-run：prompt 写到 {out}")
        set_output("generated", "false")
        return

    key = get_key()
    print("  调 DeepSeek 写稿…")
    # 12-15 加：校验不过就带上「哪里不过」重试两次（跟文摘 12-10 对齐）。
    # 当天实证：模型漏写第 1 条例句的 cn 字段，一次失败就降级成词库期，
    # 6 篇赛后稿白拉了。模型每次输出不一样，带问题重试常常就对了；
    # 三次还不过才降级词库（宁可换轨，不能把编造的原句发出去）。
    d = None
    note = ""
    for attempt in range(1, 4):
        raw = call_deepseek(prompt + note, key)
        try:
            cand = parse_json(raw)
        except Exception as e:
            print(f"  第 {attempt} 次 JSON 解析失败：{e}")
            if attempt == 3:
                break
            note = ("\n\n=== 上一版的问题（这一版必须改掉）===\n"
                    f"上一次输出不是合法 JSON：{e}\n"
                    "只输出一个 JSON 对象，字段照模板，JSON 外面不要任何文字。")
            print("  → 带上问题重试一次")
            continue
        cand = localize_names(cand)
        cand["no"] = no
        cand["date"] = game_date
        # 12-05 用户定的：首页「最近更新」按真实出稿时间排（site_build.published_at
        # 优先读这个字段）。云端补跑的稿子就是靠它跳回最前的，别删。
        cand["generated_at"] = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=8))).isoformat(timespec="seconds")
        if off:
            # 休赛期标记：date 是北京今天（没有比赛日），站点生成器要据此
            # 跳过「美国比赛日 +1 天」的换算，否则整期会显示成明天。
            cand["offseason"] = True
            cand["mode"] = "news"
        cand["_words_history"] = words + [
            f"{no:03d} {cand.get('word', '')}（{game_date}）"]
        try:
            validate(cand, materials, words)
            d = cand
            break
        except RuntimeError as e:
            print(f"  第 {attempt} 次校验没过：{e}")
            if attempt == 3:
                break
            note = ("\n\n=== 上一版的问题（这一版必须改掉）===\n" + str(e) +
                    "\nquote 必须从上面素材里逐字复制一整句（不改写、不拼接）；"
                    "examples 每条的 en 和 cn 都要写全；word 不能是已讲过的词；"
                    "中文球员名只能用对照表里的写法。")
            print("  → 带上问题重试一次")

    if d is None:
        # 模型写飞了（原句对不上素材 / 词条撞车）且重试三次仍不过，就别硬发，
        # 改讲词库：栏目不断更，也不会把编造的原句发出去。
        emit_lexicon(game_date, "新闻稿校验没过", force=args.force)
        return

    dst = SAMPLES / f"每日英语-{no:03d}.json"
    dst.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[写入] {dst}")

    # 排版（跟本机 columns.py 调的是同一个脚本）
    eng = ROOT / "scripts" / "daily_english.py"
    subprocess.run([sys.executable, str(eng), str(dst)], cwd=ROOT, check=True)
    set_output("generated", "true")
    set_output("no", f"{no:03d}")
    set_output("word", str(d.get("word", "")))
    print(f"[完成] 每日篮球英语 {no:03d} 期已生成")


if __name__ == "__main__":
    main()
