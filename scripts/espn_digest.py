#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ESPN 文摘 · 每天上午自动出一期（云端 GitHub Actions 跑，也可本机手动）。

链路：拉 NBA 新闻列表 → 挑一篇正文完整的 → 拉全文 → DeepSeek 选段并写中文解读
     → 两层硬校验 → 排版成 md / html → 交给站点生成器上线。

合规口径（用户 2026-12-03 拍板「摘段 + 中文解读」）：
  · 每期最多摘 3 段英文原文，累计 ≤180 词，且不超过全文 18%；
  · 英文必须**逐字**出自原文，脚本按归一化文本比对，找不到就整期作废；
  · 中文解读是「这段在讲什么 + 表达点」，不是逐句翻译——prompt 里明令禁止；
  · 出处、作者、日期、原文链接、版权声明齐全；不用 ESPN 的图（图片另有授权）。

用法：
  python scripts/espn_digest.py                 # 自动挑一篇，出稿
  python scripts/espn_digest.py --dry-run       # 只选文 + 写 prompt，不调 API
  python scripts/espn_digest.py --id 50672733   # 指定 article id
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
KEY_FILE = ROOT / ".workbuddy" / "deepseek.key"
API_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
NEWS = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/news?limit=14"
STORY = "https://now.core.api.espn.com/v1/sports/news/{}"

MAX_PAIRS = 3
MAX_WORDS = 180          # 英文累计词数上限
MAX_RATIO = 0.18         # 占全文比例上限（比「不超过 15%」留一点余量给模型）

# 收尾档「降门槛」（12-14 用户定）：22 点之后那档看门狗是当天最后一次机会，
# 与其空手收工，不如接受短稿。12-14 白天就是这么丢的——ESPN 当天只发了三篇
# 230–280 词的短讯，18% 预算只有 42–49 词，全被 70 词门槛挡在门外，两档看门狗
# 连续标红。降门槛只降「值不值得摘」，不碰 18% 比例上限（版权口径，别动）。
LOWBAR_MIN_BUDGET = 36   # 默认 70 → 收尾档 36（全文约 200 词即可）
LOWBAR_MAX_WORDS = 110   # 长稿在收尾档也压到 110 词，摘得更短
MIN_PAIR_WORDS = 25      # 单段英文下限
LOWBAR_MIN_PAIR_WORDS = 18

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def bj_today() -> date:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).date()


def bj_now() -> datetime:
    return datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))


# 文摘是「中午 12:07 出当天这期」的栏目（12-12 用户定）。GitHub 的 schedule
# 会积压：12-11 白天的三档一条都没触发，全被拖到 12-12 凌晨 04:41 才投递，
# 那一跑看到「北京今天还没有文摘」就把当天这期出掉了，白天三档反而全秒退。
# 所以 11:00 之前跑到一律不写稿 —— 迟到的投递空转，额度留给白天的档和看门狗。
DIGEST_FROM_HOUR = 11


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


def words(s: str) -> int:
    return len(re.findall(r"[A-Za-z][A-Za-z'’\-]*", s or ""))


def norm(s: str) -> str:
    """归一化：空白压平、引号统一，用于逐字比对（不改变词序）。"""
    s = re.sub(r"\s+", " ", s or "").strip()
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2014", "—").replace("\u2013", "–")
    return s


# ------------------------------------------------------------------ 抓取

def list_candidates() -> list[dict]:
    d = http_json(NEWS)
    out = []
    for a in d.get("articles") or []:
        href = ((a.get("links") or {}).get("web") or {}).get("href") or ""
        m = re.search(r"/story/_/id/(\d+)", href)
        if not m:
            continue                      # 赛程预告 / 视频页不是文章
        if a.get("premium"):
            continue                      # ESPN+ 付费文，只有前面一截，别摘
        out.append({"id": m.group(1), "headline": (a.get("headline") or "").strip(),
                    "url": href.split("?")[0], "published": a.get("published") or ""})
    return out


def fetch_story(aid: str) -> dict | None:
    """返回 {title, byline, published, paragraphs, text, words}；取不到返回 None。"""
    try:
        d = http_json(STORY.format(aid), 30)
    except Exception as e:
        print(f"  ! {aid} 正文取不到：{type(e).__name__}")
        return None
    hl = (d.get("headlines") or [{}])[0]
    if hl.get("premium"):
        return None
    story = hl.get("story") or hl.get("shortLinkText") or ""
    if not story:
        return None
    paras = [norm(re.sub(r"<[^>]+>", " ", p)) for p in re.split(r"</p>", story)]
    paras = [p for p in paras if words(p) >= 12]
    if len(paras) < 4:
        return None
    text = "\n\n".join(paras)
    return {
        "title": norm(re.sub(r"<[^>]+>", "", hl.get("headline") or "")),
        "byline": (hl.get("byline") or "").strip() or "ESPN",
        "published": (hl.get("published") or "")[:10],
        "paragraphs": paras,
        "text": text,
        "words": words(text),
    }


def used_ids() -> set[str]:
    out = set()
    for p in SAMPLES.glob("ESPN文摘-*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        aid = str(d.get("source_id") or "")
        if aid:
            out.add(aid)
    return out


def pick(cands: list[dict], used: set[str], force_id: str | None,
         lowbar: bool = False) -> tuple[dict, dict]:
    """选一篇「值得读」的：比赛报道 / 人物特写优先，榜单、工具介绍、盘口这类直接否掉。

    榜单类文章（mock draft、trade grades、trade tracker）整篇是列表，摘一段读者也
    接不上前后文，做成文摘没有意义。

    lowbar=True 是收尾档的让步：门槛从 70 词降到 36 词、上限压到 110 词。
    """
    reject = re.compile(
        r"mock draft|trade builder|trade tracker|trade grades|power ranking|"
        r"\bodds\b|how to watch|what to know|live updates|fantasy|betting|"
        r"\bpicks\b|preview\b|buzz", re.I)
    good = re.compile(
        r"history|record|return|rally|rallies|erupt|lead|carries|stuns|edge|surge|"
        r"lifts|fuels|sparks|dominat|clutch|comes back|overtime|buzzer", re.I)

    cap = LOWBAR_MAX_WORDS if lowbar else MAX_WORDS
    floor = LOWBAR_MIN_BUDGET if lowbar else 70
    ids = [force_id] if force_id else [c["id"] for c in cands if c["id"] not in used]
    best = None
    for aid in ids[:10]:
        meta = next((c for c in cands if c["id"] == aid), {"id": aid, "url": "", "headline": ""})
        if not force_id and reject.search(meta.get("headline") or ""):
            print(f"  跳过 {aid}（榜单/工具/盘口类）：{meta.get('headline','')[:40]}")
            continue
        st = fetch_story(aid)
        if not st:
            continue
        # 词数预算按原文长度算：短稿只能摘一段，长稿最多 180 词。
        # 低于 floor 就没有摘录价值了（一两句话撑不起一期），直接跳过。
        st["budget"] = min(cap, int(st["words"] * MAX_RATIO))
        if st["budget"] < floor:
            print(f"  跳过 {aid}（全文只有 {st['words']} 词，可摘预算 {st['budget']} 词）")
            continue
        score = 0
        if 600 <= st["words"] <= 1400:
            score += 4
        elif 400 <= st["words"] < 600:
            score += 2
        elif 1400 < st["words"] <= 1800:
            score += 1
        if 8 <= len(st["paragraphs"]) <= 35:
            score += 2
        if good.search(st["title"]):
            score += 1
        print(f"  候选 {aid}：{st['words']} 词 / {len(st['paragraphs'])} 段 / "
              f"预算 {st['budget']} 词 / score={score}｜{st['title'][:46]}")
        if best is None or score > best[0]:
            best = (score, meta, st)
        if force_id:
            break
    if not best:
        raise RuntimeError("没有可用的候选文章（可能都被用过、或都取不到正文）")
    return best[1], best[2]


# ------------------------------------------------------------------ 写稿

RULE3 = "3. 每段英文 2–4 句、约 60–90 词，总共最多 3 段、不超过 180 词。宁可少而准。"
RULE3_LOW = ("3. 本期是收尾补位的短稿：**只摘 1 段**、2–3 句、约 30–50 词，不要摘第二段；"
             "中文解读压到 3–4 句。宁可少而准。")

SYSTEM_PROMPT = f"""你是篮球报道的双语编辑，为中文读者做「ESPN 文摘」：摘几段英文原文，再用中文讲清楚这段在说什么。

铁律（违者整期作废）：
1. 你只能从用户给的段落里**原样复制**英文句子，一个字都不许改、不许拼接不同段落、不许自己编英文。
2. 中文部分是「解读」不是「翻译」：说清这段的背景、人物、在比赛里的意思，再点出 1–3 个值得记的表达。
   禁止逐句对译（不要出现「第一句…第二句…」或把每句英文都翻一遍）。
{RULE3}
4. 中文里不要引入原文没有的数字、比分、人名、纪录。原文没写的事就不写。
5. 标题用中文自拟，不要直译原文标题。
6. 语气像跟球迷朋友讲一篇文章，不要媒体腔、不要 AI 腔、不要「本文将」。
7. 每期都要给「标题解析」title_note：拆 ESPN 标题怎么写出来的，1–4 个语言点。
   只讲标题里**真实出现**的词或结构（每条的 text 必须能在标题里逐字找到），
   讲的是写法——省略了什么、用的是什么时态、哪个词用得妙，不是把标题翻一遍。
8. 只输出 JSON，字段照模板，不多不少，JSON 外面不要任何文字。"""


def system_prompt(lowbar: bool) -> str:
    """收尾档换掉第 3 条铁律：只摘 1 段、更短。"""
    return SYSTEM_PROMPT.replace(RULE3, RULE3_LOW) if lowbar else SYSTEM_PROMPT


def build_prompt(no: int, meta: dict, st: dict, lowbar: bool = False) -> str:
    paras = "\n".join(f"[P{i}] {p}" for i, p in enumerate(st["paragraphs"], 1))
    today = bj_today()
    label = f"{today.year} 年 {today.month} 月 {today.day} 日"
    budget = st.get("budget", MAX_WORDS)
    if lowbar:
        # 短稿的预算本来就窄（36–50 词），建议区间要压在预算之内，
        # 否则模型照着「30–50 词」给，很容易踩线超预算白跑一轮重试。
        lo = max(LOWBAR_MIN_PAIR_WORDS, budget - 16)
        hi = max(lo + 6, budget - 3)
        budget_rule = (f"英文原文累计不得超过 {budget} 词，**只摘 1 段**（2–3 句、约 {lo}–{hi} 词）。\n"
                       f"这一段把一个意思讲清就够，宁可少摘，不要凑数——超出预算整期作废。")
        en_hint = f"从上面段落里逐字复制的英文（2-3 句，{lo}-{hi} 词）"
        cn_hint = "中文解读：这段在说什么 + 为什么重要 + 一两个表达点（100-150 字，可含 **加粗**）"
    else:
        budget_rule = (f"英文原文累计不得超过 {budget} 词。每段 45–90 词（2–4 句），能用 2 段就别用 3 段，\n"
                       f"只能用 1 段也行。宁可少摘，不要凑数——超出预算整期作废。")
        en_hint = "从上面段落里逐字复制的英文（2-4 句，45-90 词）"
        cn_hint = "中文解读：这段在说什么 + 为什么重要 + 一两个表达点（150-250 字，可含 **加粗**）"
    return f"""本期期号：{no:03d}
出稿日期：{today.isoformat()}（{label}，北京时间）

=== ESPN 原文（英文只能从这里逐字复制；[P#] 是段落编号，不要抄进正文）===
标题：{st['title']}
作者：{st['byline']}
发布：{st['published']}
全文词数：{st['words']}

{paras}

=== 词数预算（硬上限）===
{budget_rule}

=== 输出 JSON 模板（照抄结构）===
{{
  "no": {no},
  "date": "{today.isoformat()}",
  "date_label": "{label}",
  "title": "中文自拟标题（≤18 字，不要直译原文标题）",
  "summary": "一句话说这篇讲了什么（≤40 字）",
  "why": "为什么挑这篇，1-2 句中文，讲它值在哪（不要复述摘要）",
  "source_title": "{st['title']}",
  "source_url": "{meta.get('url','')}",
  "source_byline": "{st['byline']}",
  "source_date": "{st['published']}",
  "source_id": "{meta.get('id','')}",
  "title_note": {{
    "read": "这个标题怎么读（≤80 字）：一句话交代「谁 + 做了什么 + 结果」，再说它省略了什么、时态为何用现在时",
    "points": [
      {{
        "text": "标题里的一个词或短语（逐字，2-30 字符，必须出现在标题里）",
        "kind": "词义",
        "note": "中文说明，≤60 字：字面、语境、为什么这么用（kind 只能是 词义/搭配/语法/语气）"
      }}
    ]
  }},
  "pairs": [
    {{
      "en": "{en_hint}",
      "cn": "{cn_hint}",
      "keys": [
        {{"text": "英文原段里的一个表达（逐字，3-30 字符）", "note": "中文说明，≤40 字"}}
      ]
    }}
  ],
  "takeaway": "**一句话带走**（≤30 字）",
  "source_note": "本文节选并解读 ESPN 原文（{{原文标题}}，{{作者}}，{{日期}}），版权归原作者所有；中文解读为原创。",
  "disclaimer": "与 ESPN、NBA 及任何转播平台无关联。"
}}

只输出 JSON。"""


def call_deepseek(prompt: str, key: str, lowbar: bool = False) -> str:
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "system", "content": system_prompt(lowbar)},
                     {"role": "user", "content": prompt}],
        "temperature": 0.6,
        "max_tokens": 3000,
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "User-Agent": "espn-digest/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as f:
                return json.load(f)["choices"][0]["message"]["content"]
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  API 重试 {attempt+1}/3：{e}")
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("DeepSeek 调用失败")


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*", "", text.strip())
    text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


# ------------------------------------------------------------------ 硬校验

# 自动对齐的相似度下限：模型把「同一段」改动几个字时，按原文回填；
# 换段、拼接两段、自己补句子，相似度会掉到 0.85 以下，那种不猜，交给重试。
ALIGN_MIN = 0.85
ALIGN_KEY_MIN = 0.90


def align_pairs(d: dict, st: dict) -> int:
    """把模型写歪的英文段**对齐回原文**，返回回填了几处。

    12-10 的实证：模型抄第 2 段时改了几个字（比如把原文的某个词换成同义词），
    逐字校验不过 → 整期作废，栏目整天断更；代价太大，而且模型每次输出不同，
    靠「重跑一遍」只能碰运气。这里的做法是：用最长共同块在原句里定位，
    按模型给的词数切出原文的同样长一段，回填成原文的真实片段。
    只要改动是「同一段里换字」，回填就是对的；改动过大不猜（宁缺勿错）。

    必须在 validate() 之前调用 —— validate 只看结果是否逐字命中，不看来源。
    """
    src = norm(st.get("text") or "")
    b = src.split()
    if not b:
        return 0
    src_low = src.lower()
    bl = [t.lower() for t in b]
    fixed = 0

    for i, pair in enumerate(d.get("pairs") or [], 1):
        if not isinstance(pair, dict):
            continue
        en = norm(pair.get("en") or "")
        if en and en.lower() not in src_low:
            a = en.split()
            al = [t.lower() for t in a]
            if len(a) >= 5:
                sm = difflib.SequenceMatcher(None, al, bl, autojunk=False)
                blocks = [x for x in sm.get_matching_blocks() if x.size]
                if blocks:
                    blk = max(blocks, key=lambda x: x.size)
                    # 定位块本身要够长，否则「同段」这个前提不成立
                    if blk.size >= max(6, len(a) // 2):
                        off = blk.b - blk.a
                        if 0 <= off and off + len(a) <= len(b):
                            cand = b[off: off + len(a)]
                            ratio = difflib.SequenceMatcher(
                                None, al, [t.lower() for t in cand],
                                autojunk=False).ratio()
                            if ratio >= ALIGN_MIN:
                                pair["en"] = " ".join(cand)
                                print(f"  第 {i} 段英文与原文有出入，"
                                      f"已按原文回填（相似度 {ratio:.0%}）")
                                fixed += 1

        # 关键表达同理：模型改了英文，它标的 keys 也跟着歪；在回填后的段落里
        # 找最像的一段换掉，找不到就留给 validate 报错（触发重试）。
        en_now = norm(pair.get("en") or "")
        at = en_now.split()
        for k in pair.get("keys") or []:
            if not isinstance(k, dict):
                continue
            t = norm(k.get("text") or "")
            if not t or t.lower() in en_now.lower():
                continue
            kt = t.split()
            if not (2 <= len(kt) <= len(at)):
                continue
            best = None
            for start in range(len(at) - len(kt) + 1):
                r = difflib.SequenceMatcher(
                    None, [w.lower() for w in kt],
                    [w.lower() for w in at[start: start + len(kt)]],
                    autojunk=False).ratio()
                if r >= ALIGN_KEY_MIN and (best is None or r > best[0]):
                    best = (r, start)
            if best:
                k["text"] = " ".join(at[best[1]: best[1] + len(kt)])
                fixed += 1
    return fixed


def validate(d: dict, st: dict, lowbar: bool = False) -> None:
    required = ["title", "summary", "why", "source_title", "source_url",
                "source_byline", "source_date", "pairs", "takeaway",
                "source_note", "disclaimer"]
    missing = [k for k in required if k not in d]
    if missing:
        raise RuntimeError(f"JSON 缺字段：{missing}")

    pairs = d["pairs"]
    max_pairs = 2 if lowbar else MAX_PAIRS
    min_pair = LOWBAR_MIN_PAIR_WORDS if lowbar else MIN_PAIR_WORDS
    if not isinstance(pairs, list) or not (1 <= len(pairs) <= max_pairs):
        raise RuntimeError(f"摘录段数必须是 1–{max_pairs} 段，现在是 {len(pairs)}")

    hay = norm(st["text"]).lower()
    total = 0
    for i, pair in enumerate(pairs, 1):
        en = norm(pair.get("en") or "")
        if words(en) < min_pair:
            raise RuntimeError(f"第 {i} 段英文太短（{words(en)} 词），可能没复制对")
        if en.lower() not in hay:
            raise RuntimeError(f"第 {i} 段英文没在原文里逐字找到，拒绝发布：{en[:60]}…")
        for k in pair.get("keys") or []:
            t = norm(k.get("text") or "")
            if t and t.lower() not in en.lower():
                raise RuntimeError(f"第 {i} 段的关键表达「{t}」不在该段英文里")
        if not (pair.get("cn") or "").strip():
            raise RuntimeError(f"第 {i} 段缺中文解读")
        total += words(en)

    ratio = total / max(1, st["words"])
    budget = st.get("budget", MAX_WORDS)
    if total > budget:
        raise RuntimeError(f"英文累计 {total} 词，超过预算 {budget} 词")
    if ratio > MAX_RATIO:
        raise RuntimeError(f"英文占全文 {ratio:.0%}，超过上限 {MAX_RATIO:.0%}")
    if norm(d["title"]) == norm(d["source_title"]):
        raise RuntimeError("中文标题照抄了原文标题，改一个自拟的")
    print(f"  校验通过：英文 {total} 词（占全文 {ratio:.1%}）、"
          f"{len(pairs)} 段逐字命中、关键表达都在段内")


def check_title_note(d: dict) -> None:
    """「标题解析」的软校验：给了就查严，没给只警告。

    每条语言点的 text 必须能在原文标题里逐字找到——这一条是防编造的命门，
    模型很容易顺手讲一个「标题里其实没有」的说法。read 可以为空（只出词点）。
    """
    tn = d.get("title_note")
    if not isinstance(tn, dict) or not (tn.get("points") or []):
        print("  ! 本期没给 title_note，页面不渲染「标题解析」")
        return
    pts = tn.get("points")
    if not isinstance(pts, list) or len(pts) > 4:
        raise RuntimeError(f"标题解析最多 4 个语言点，现在是 {len(pts)}")
    src = norm(d.get("source_title") or "").lower()
    for i, p in enumerate(pts, 1):
        t = norm(str(p.get("text") or "")).strip()
        if not t:
            raise RuntimeError(f"标题解析第 {i} 条没有 text")
        if t.lower() not in src:
            raise RuntimeError(f"标题解析第 {i} 条的「{t}」不在原文标题里")
        if not str(p.get("note") or "").strip():
            raise RuntimeError(f"标题解析第 {i} 条缺 note")
    print(f"  标题解析：{len(pts)} 个语言点，全部命中标题原文")


def next_no() -> int:
    nums = [int(m.group(1)) for p in SAMPLES.glob("ESPN文摘-*.json")
            if (m := re.search(r"(\d+)$", p.stem))]
    return max(nums, default=0) + 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只选文 + 写 prompt，不调 API")
    ap.add_argument("--id", dest="force_id", help="指定 ESPN article id")
    ap.add_argument("--no-layout", action="store_true", help="只写 JSON，不排版")
    ap.add_argument("--force", action="store_true", help="今天已经出过稿也再出一期")
    ap.add_argument("--lowbar", action="store_true",
                    help="收尾档兜底：候选门槛 70→36 词，只摘 1 段、更短（看门狗 22 点后传）")
    args = ap.parse_args()

    # --force / --id / --dry-run 都是人工操作，不受时段闸门限制
    if not (args.force or args.force_id or args.dry_run):
        now = bj_now()
        if now.hour < DIGEST_FROM_HOUR:
            print(f"现在是北京 {now:%H:%M}，文摘按中午出稿，{DIGEST_FROM_HOUR}:00 之前不写稿。")
            print("  这多半是 GitHub 积压的迟到投递；当天这期等 12:07 起的档或看门狗来补。")
            return 0
    if not args.force:
        today = bj_today().isoformat()
        done = [p.name for p in SAMPLES.glob("ESPN文摘-*.json")
                if json.loads(p.read_text(encoding="utf-8")).get("date") == today]
        if done:
            print(f"今天（{today}）已经出过 {done}，跳过。要重出加 --force")
            return 0

    print(f"[1/5] 拉 ESPN 新闻列表（北京 {bj_today()}）")
    cands = list_candidates()
    used = used_ids()
    print(f"  候选 {len(cands)} 篇，历史已用 {len(used)} 篇")
    if not cands:
        raise SystemExit("列表为空，跳过")

    print("[2/5] 选文并拉全文")
    if args.lowbar:
        print(f"  收尾档：候选门槛 {LOWBAR_MIN_BUDGET} 词、上限 {LOWBAR_MAX_WORDS} 词（正常档 70 / {MAX_WORDS}）")
    meta, st = pick(cands, used, args.force_id, lowbar=args.lowbar)
    print(f"  → {st['title']}｜{st['byline']}｜{st['published']}｜{st['words']} 词")

    no = next_no()
    prompt = build_prompt(no, meta, st, args.lowbar)
    if args.dry_run:
        out = ROOT / ".workbuddy" / "tmp" / "digest_prompt.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(prompt, encoding="utf-8")
        print(f"  dry-run：prompt → {out}")
        return 0

    print("[3/5] 调 DeepSeek 选段 + 写中文解读")
    # 12-10 加：校验不过就带上「哪里不过」重试两次。
    # 实证：12-10 两档（12:53 / 14:14）都是同一篇稿，模型把第 2 段英文
    # 改动了几个字，整期作废 —— 模型每次输出不一样，同一篇重跑一遍常常就对了。
    # 整期作废的代价太大（栏目整天断更），所以给它两次改正机会；
    # 三次还不过才真的不发（宁可缺，不能错）。
    key = get_key()
    d = None
    note = ""
    for attempt in range(1, 4):
        raw = call_deepseek(prompt + note, key, args.lowbar)
        cand = parse_json(raw)
        cand["no"] = no
        if args.lowbar:
            cand["lowbar"] = True
        # 12-05 用户定的：首页「最近更新」按真实出稿时间排（site_build.published_at
        # 优先读这个字段）。补跑的稿子靠它跳回最前。
        cand["generated_at"] = datetime.now(timezone.utc).astimezone(
            timezone(timedelta(hours=8))).isoformat(timespec="seconds")
        cand["source_id"] = meta.get("id", "")
        cand["source_url"] = meta.get("url", "")
        cand["_source_words"] = st["words"]
        try:
            # 先对齐再校验：模型「抄错几个字」是最常见的失败，能自动修就别整期作废
            # （12-10 就是这么连丢三档的）。对齐不了才靠下面的重试。
            align_pairs(cand, st)
            validate(cand, st, args.lowbar)
            check_title_note(cand)
            d = cand
            break
        except RuntimeError as e:
            print(f"  第 {attempt} 次校验没过：{e}")
            if attempt == 3:
                raise
            note = ("\n\n=== 上一版的问题（这一版必须改掉）===\n" + str(e) +
                    "\npairs[].en 只能从上面 [P#] 段落里**整段复制**：一个字、一个标点、"
                    "一个大小写都不能改，也不要自己拼接两段；中文解读放 pairs[].cn，"
                    "不要混进 en 里。")
            print("  → 带上问题重试一次")
    assert d is not None

    dst = SAMPLES / f"ESPN文摘-{no:03d}.json"
    dst.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[4/5] 写入 {dst}")

    if not args.no_layout:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "digest_layout.py"), str(dst)],
                       cwd=ROOT, check=True)
    print(f"[5/5] ESPN 文摘 {no:03d} 期完成")

    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write("generated=true\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
