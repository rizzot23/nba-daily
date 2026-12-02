#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一球不落 · 头条号发布素材导出（本机一键，不接云端、不自动发布）

用户 2026-11-25 定的半自动方案：头条号不给个人创作者发文接口，发布只能
人工在 mp.toutiao.com 点。脚本只把已有的成品转成头条能直接粘的格式：
标题候选（≤30 字）、正文、话题标签、封面路径、AI 声明提示。

**既定定位别改**：README 早就定过头条号只发「今日主打」那一场深读 ——
同一套战报搬过去会被头条判「批量同质化 / 模板化」降权。所以清单里今日
主打排第一并标「推荐」；战报 / 每日篮球英语 / 留洋也导出，但标「可选，自己
拿主意」，不默认三篇全发。feature.md 是施工图不是成品，正文得自己写。

数据源：
  战报素材 → 线上 latest.json / feature.json / feature.md / report.html / cover.png
             （本地 docs/ 是旧的：战报走云端 Actions，本机不回写，
               尤其 cover.png 永远停在旧比赛日）
             拉不到才回退本地，并明确提示用了旧稿 / 旧封面。
  每日篮球英语 → samples/每日英语-NNN.json + .md（文件名沿用旧名，取期号最大）
  留洋周报 → samples/中国球员留洋-样例.md

产物（全在 samples/头条/，纯本地，不进公开仓库）：
  头条发布清单.html          打开这一页看四篇的标题 / 标签 / 封面 / 注意事项
  今日主打-YYYY-MM-DD.html  浏览器打开 → 全选 → 复制 → 粘头条编辑器
  同名 .md                  发布卡 + 正文，供本地复核
  中国球员留洋-*.html        主版用 ▍◆【】｜ 做文字层次，不依赖会被洗掉的样式
  中国球员留洋-*-纯文本版.*  更保守的兜底（只用段落 + 加粗 / 纯文字）

用法：
  双击 toutiao.bat，或 python scripts/toutiao_export.py
  python scripts/toutiao_export.py --offline               # 不联网，只用本地 docs
  python scripts/toutiao_export.py --only feature english  # 只导某几篇
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
DOCS = ROOT / "docs"
OUT = SAMPLES / "头条"
BASE = "https://rizzot23.github.io/nba-daily/"

INK = "#1f2329"
MUTED = "#6b7280"
ACCENT = "#c2410c"
LINE = "#e5e7eb"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


# ---------------------------------------------------------------- 工具

def fetch(name: str, offline: bool = False) -> Optional[str]:
    """线上优先；失败回退本地 docs 并在终端明确提示，别拿旧稿冒充当天。"""
    local = DOCS / name
    if not offline:
        url = BASE + name + "?t=" + str(int(time.time()))
        try:
            req = urllib.request.Request(
                url, headers={"Cache-Control": "no-cache", "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as exc:
            print(f"  ! 线上 {name} 拉取失败（{str(exc)[:70]}）", end="")
    if local.exists():
        print(f" → 回退本地 {local}（可能不是最新）")
        return local.read_text(encoding="utf-8")
    print(" → 本地也没有，跳过")
    return None


def fetch_cover(date: str, offline: bool = False) -> str:
    """把线上最新 cover.png 落到 samples/头条/，按比赛日命名；拿不到就回退本地并明说。

    战报封面由云端 Actions 每天生成、不回写本地 docs/，所以 docs/cover.png 永远是旧的。
    头条不认外链图、必须后台上传，这里给的是能直接拖进后台的本地文件。
    """
    name = f"封面-{date}.png" if date else "封面-latest.png"
    target = OUT / name
    if not offline:
        url = BASE + "cover.png?t=" + str(int(time.time()))
        try:
            req = urllib.request.Request(
                url, headers={"Cache-Control": "no-cache", "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read()
            if raw[:8] != b"\x89PNG\r\n\x1a\n":
                raise ValueError("线上返回的不是 PNG")
            target.write_bytes(raw)
            print(f"  封面：线上最新 → {target.relative_to(ROOT)}（{len(raw)} 字节）")
            return str(target.relative_to(ROOT))
        except Exception as exc:
            print(f"  ! 线上封面拉取失败（{str(exc)[:70]}）", end="")
    local = DOCS / "cover.png"
    if local.exists():
        print(f" → 回退本地 {local.relative_to(ROOT)}（注意：本地封面可能是旧的）")
        return str(local.relative_to(ROOT))
    print(" → 本地也没有封面图")
    return "（封面图缺失，需手动准备）"


def esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def inline(s: str) -> str:
    """**强调** / `英文` / *斜体* → 内联样式，头条编辑器对 class / <style> 会过滤。"""
    s = esc(s)
    s = re.sub(r"`([^`]+)`",
               r'<span style="color:#1d4ed8;background:#f3f4f6;padding:0 3px;">\1</span>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    return s


P_STYLE = (f"margin:0 0 14px;font-size:16px;line-height:1.85;color:{INK};"
           "word-break:break-word;")
H_STYLE = {
    1: f"font-size:22px;line-height:1.45;color:{INK};margin:26px 0 14px;font-weight:700;",
    2: f"font-size:18px;line-height:1.5;color:{ACCENT};margin:26px 0 12px;font-weight:700;",
    3: f"font-size:16px;line-height:1.5;color:{INK};margin:20px 0 10px;font-weight:700;",
}
Q_STYLE = (f"margin:0 0 16px;padding:12px 14px;border-left:3px solid {ACCENT};"
           f"background:#fafafa;color:{MUTED};font-size:15px;line-height:1.8;")


def md_to_html(md: str, strip_h1: bool = False) -> str:
    """轻量 markdown → 内联 HTML。只支持这几篇稿子实际用到的几种结构。"""
    out, para = [], []

    def flush() -> None:
        if para:
            out.append(f'<p style="{P_STYLE}">' + "<br>".join(inline(x) for x in para) + "</p>")
            para.clear()

    lines = md.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            flush()
            i += 1
            continue

        # 表格（英语稿的词义对照、feature 的两平台差异表）
        if s.startswith("|") and s.endswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            if rows:
                th = "".join(f'<th style="padding:8px;border:1px solid {LINE};'
                             f'background:#f9fafb;text-align:left;">{inline(c)}</th>'
                             for c in rows[0])
                trs = []
                for row in rows[1:]:
                    trs.append("<tr>" + "".join(
                        f'<td style="padding:8px;border:1px solid {LINE};">{inline(c)}</td>'
                        for c in row) + "</tr>")
                out.append(f'<table style="width:100%;border-collapse:collapse;'
                           f'font-size:14px;margin:0 0 16px;">'
                           f"<thead><tr>{th}</tr></thead><tbody>{''.join(trs)}</tbody></table>")
            continue

        # 引用（可多行）
        if s.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            out.append(f'<blockquote style="{Q_STYLE}">' +
                       "<br>".join(inline(x) for x in quote) + "</blockquote>")
            continue

        m = re.match(r"^(#{1,3})\s+(.*)$", s)
        if m:
            flush()
            level = len(m.group(1))
            if not (strip_h1 and level == 1):
                out.append(f'<h{level} style="{H_STYLE[level]}">{inline(m.group(2))}</h{level}>')
            i += 1
            continue

        if re.fullmatch(r"-{3,}", s):
            flush()
            out.append(f'<hr style="border:0;border-top:1px solid {LINE};margin:22px 0;">')
            i += 1
            continue

        if re.match(r"^(?:[-*]|\d+\.)\s+", s):
            flush()
            ordered = bool(re.match(r"^\d+\.\s+", s))
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines):
                cur = lines[i].strip()
                item = re.match(r"^(?:[-*]|\d+\.)\s+(.*)$", cur)
                if item:
                    items.append(item.group(1))
                    i += 1
                elif items and lines[i].startswith(("   ", "\t")) and cur:
                    items[-1] += "<br>" + cur       # 英语例句的续行
                    i += 1
                else:
                    break
            lis = "".join(f'<li style="margin:0 0 8px;line-height:1.8;">{inline(x)}</li>'
                          for x in items)
            out.append(f'<{tag} style="margin:0 0 16px;padding-left:24px;'
                       f'font-size:16px;color:{INK};">{lis}</{tag}>')
            continue

        para.append(s)
        i += 1
    flush()
    return "\n".join(out)


def simple_md_to_html(md: str) -> str:
    """头条编辑器兜底版：只输出 <p> + <strong>，不依赖任何 CSS。

    公众号那版留洋稿用了 section / 背景色 / 左边框 / 圆角标签，头条会全洗掉；
    这里把标题、列表、分隔线都退化成纯文字标记，粘过去不会因为样式被过滤而跑版。
    """
    out = []
    for raw in md.splitlines():
        s = raw.strip()
        if not s:
            continue
        if re.fullmatch(r"-{3,}", s):
            out.append("<p>———</p>")
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", s)
        if m:
            out.append(f"<p><strong>{inline(m.group(2))}</strong></p>")
            continue
        if s.startswith(">"):
            out.append(f"<p>{inline(re.sub(r'^>\s?', '', s))}</p>")
            continue
        if re.match(r"^(?:[-*]|\d+\.)\s+", s):
            s = re.sub(r"^(?:[-*]|\d+\.)\s+", "· ", s)
        out.append(f"<p>{inline(s)}</p>")
    return "\n".join(out)


def simple_txt(md: str) -> str:
    """再退一步：连富文本都不要，纯文字保留行，粘进任何编辑器都不跑版。"""
    lines = []
    for raw in md.splitlines():
        s = raw.strip()
        if not s:
            continue
        if re.fullmatch(r"-{3,}", s):
            lines.append("———")
            continue
        s = re.sub(r"^#{1,3}\s+", "", s)
        s = re.sub(r"^>\s?", "", s)
        s = re.sub(r"^(?:[-*]|\d+\.)\s+", "· ", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        lines.append(s)
    return "\n".join(lines)


def decorate_ncaa_md(md: str) -> str:
    """留洋稿的文字装饰：不靠背景 / 边框（头条会洗），只靠符号和可见分隔线。"""
    out = []
    for raw in md.splitlines():
        s = raw
        if re.fullmatch(r"\s*-{3,}\s*", s):
            out.append("— — — — — —")
            continue
        m = re.match(r"^(#{2,3})\s+(.*)$", s)
        if m:
            mark = "▍" if len(m.group(1)) == 2 else "◆ "
            s = f"{m.group(1)} {mark}{m.group(2)}"
        if s.startswith("- "):
            s = re.sub(r"^(-\s+\*\*[^*]+\*\*)\s*(?:·\s*)?", r"\1 ｜ ", s)
        s = re.sub(r"^评级 \*\*([^*]+)\*\*\s*——\s*", r"【\1】｜ ", s)
        out.append(s)
    return "\n".join(out)


def clip(s: str, n: int = 30) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def numbered(titles) -> str:
    return "\n".join(f"{i}. {t}（{len(t)} 字）"
                     for i, t in enumerate(titles, 1))


def find_head_game(data: dict) -> dict:
    head = data.get("headline", "")
    for g in data.get("games", []):
        if f"{g['away']} {g['away_score']}-{g['home_score']} {g['home']}" == head:
            return g
    return {}


def game_spot(g: dict) -> str:
    dr = g.get("drama") or {}
    if g.get("overtimes"):
        return f"加时 {dr.get('lead_changes') or 0} 次交替领先"
    if dr.get("clutch"):
        return "最后一球定胜负"
    lc = dr.get("lead_changes") or 0
    if lc >= 10:
        return f"交替领先 {lc} 次"
    cb = dr.get("comeback") or 0
    if cb >= 12:
        return f"一度落后 {cb} 分"
    margin = abs((g.get("home_score") or 0) - (g.get("away_score") or 0))
    if margin <= 3:
        return f"只赢 {margin} 分"
    # 头条读者不懂「拉 / 夯」这套评级黑话，兜底只报分差，不把评级名塞进标题。
    return f"赢 {margin} 分"


# ---------------------------------------------------------------- 标题 / 标签

def titles_report(d: dict):
    head = d.get("headline") or "今日战报"
    g = find_head_game(d)
    spot = game_spot(g)
    margin = abs((g.get("home_score") or 0) - (g.get("away_score") or 0))
    top = max((f for f in d.get("focus", []) if f.get("state") == "played" and f.get("pts")),
              key=lambda f: int(f["pts"]), default=None)
    titles = [f"{head}：{spot}"]
    if margin <= 8:
        titles.append(f"最后只差 {margin} 分，这场从头缠到尾")
    else:
        titles.append(f"{head}，赢下 {margin} 分靠的是这一节")
    if top:
        titles.append(f"{top['cn']} {top['pts']} 分，{top.get('team', '')}这场赢得不轻松")
    return [clip(t) for t in titles]


def titles_feature(fj: dict, d: dict):
    out = []
    if fj.get("title"):
        out.append(fj["title"])
    md_cache = getattr(titles_feature, "_md", "")
    block = re.search(r"\*\*头条号\*\*[^\n]*\n((?:\s*\d+\..*\n?)+)", md_cache)
    if block:
        for line in block.group(1).splitlines():
            t = re.sub(r"^\s*\d+\.\s*", "", line)
            t = re.sub(r"（\s*\d+\s*字\s*）\s*$", "", t).strip()
            if t:
                out.append(t)
    g = find_head_game(d)
    if g:
        out.append(f"{game_spot(g)}，这场值得单开一篇")
    uniq, seen = [], set()
    for t in out:
        t = clip(t)
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq[:3]


def titles_english(j: dict):
    word = j.get("word", "")
    day = re.search(r"(\d+)\s*月\s*(\d+)\s*日", j.get("date_label", ""))
    short = f"{day.group(1)} 月 {day.group(2)} 日" if day else "那场球"
    out = [j.get("title") or f"赛后稿里的 {word}"]
    out.append(f"{word} 什么意思？{short}那场球讲透了")
    out.append(f"课本里的 {word}，赛后稿里是这个意思")
    # 头条首次发布：第一条换成「栏目开篇」口吻，让没见过的读者知道这是个日更学英语的栏目。
    # 只动中文标题候选，正文英文原句 / 例句 / 头图副标一律不碰。
    if j.get("toutiao_first"):
        first = f"每日篮球英语开栏：今天比赛里捡个 {word}"
        return [clip(first)] + [clip(t) for t in out[:2]]
    return [clip(t) for t in out]


def titles_ncaa(md: str):
    m = re.search(r"合计\s*(\d+)\s*人\s*·\s*(\d+)\s*场比赛", md)
    people, games = (m.group(1), m.group(2)) if m else ("19", "若干")
    star = re.search(r"\*\*夯\s*\d+\s*次\*\*\s*·\s*([^\n*]+)", md)
    who = star.group(1).strip().rstrip("、，") if star else ""
    out = [f"中国球员留洋：{people} 人 · {games} 场比赛"]
    if who:
        out.append(f"{who.split('、')[0]}打出夯级表现，本周留洋怎么打的")
    out.append(f"本周 {games} 场比赛，中国球员谁最亮眼")
    return [clip(t) for t in out]


def tags_for(kind: str, d: dict = None, j: dict = None) -> str:
    base = {
        "feature": ["#NBA", "#篮球"],
        "report": ["#NBA", "#NBA战报", "#篮球"],
        "english": ["#NBA", "#英语学习", "#体育英语"],
        "ncaa": ["#中国篮球", "#留洋", "#NCAA"],
    }.get(kind, ["#NBA"])
    if kind in ("feature", "report") and d:
        g = find_head_game(d)
        for team in (g.get("away"), g.get("home")):
            if team and f"#{team}" not in base:
                base.append(f"#{team}")
    if kind == "english" and j:
        w = j.get("word", "")
        if w and f"#{w}" not in base:
            base.append(f"#{w}")
    return " ".join(base[:5])


# ---------------------------------------------------------------- 正文

def report_web_body(raw_html: str) -> str:
    """直接取网页版 report.html 的正文（本来就全内联样式），别再重排成速览。

    头条会洗掉 class / <style>，网页版恰好没有这两样；把走势图的相对路径
    换成线上绝对地址，浏览器里复制时图片才能带上。头条编辑器仍可能不收外链图，
    发布卡里会提醒手动上传本地图。
    """
    m = re.search(r"<body[^>]*>(.*?)</body>", raw_html, re.S)
    if not m:
        raise ValueError("report.html 没有 body")
    body = m.group(1).strip()
    body = body.replace('src="charts/', f'src="{BASE}charts/')
    body = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", body, flags=re.S | re.I)
    return body


def report_body(d: dict) -> str:
    md = [f"# {d.get('game_date', '')} NBA 战报 · {d.get('headline', '')}",
          f"> {d.get('lead', '')}", "", "## 焦点球星", ""]
    for f in d.get("focus", []):
        name = f"**{f.get('cn', '')}**"
        if f.get("state") == "played":
            line = (f"{name} {f.get('pts', '0')} 分 {f.get('reb', '0')} 板 "
                    f"{f.get('ast', '0')} 助 · {f.get('team', '')} "
                    f"{f.get('result', '')} {f.get('opp', '')}")
            if f.get("reason"):
                line += f" —— {f['reason']}"
        elif f.get("state") == "idle":
            line = f"{name} 今日无赛事"
        else:
            line = f"{name} 未出场"
        md.append("- " + line)
    # 不在这里重判「推荐比赛 / 其余」——那套闸门在 fetch_nba.py 里，latest.json
    # 没带分组字段。头条版只做逐场速览，免得导出件和公众号版分区对不上。
    md += ["", "## 场次速览", ""]
    for g in d.get("games", []):
        md.append(f"- **{g['away']} {g['away_score']}-{g['home_score']} {g['home']}** · "
                  f"{(g.get('rating') or {}).get('name', '')} —— "
                  f"{g.get('hook') or game_spot(g)}")
    if d.get("breakouts"):
        md += ["", "## 今日炸裂表现上榜", ""]
        for b in d["breakouts"]:
            md.append(f"- **{b.get('cn')}** {b.get('reason')}")
    if d.get("records"):
        md += ["", "## 今日破纪录", ""]
        for r in d["records"]:
            who = r.get("who") or r.get("team") or ""
            md.append(f"- **{who}** {r.get('cn')} · {r.get('game', '')}")
    if d.get("best_action"):
        a = d["best_action"]
        md += ["", "## 今日最佳一球", "",
               f"{a.get('player')} · {a.get('game', '')} · 第 {a.get('period')} 节 "
               f"剩 {a.get('clock_sec')} 秒"]
    t = d.get("tomorrow") or {}
    if t.get("pick"):
        p = t["pick"]
        md += ["", "## 明日焦点", "",
               f"{t.get('date_cn', '')} 共 {t.get('total', 0)} 场，"
               f"值得关注：{p.get('away')} @ {p.get('home')}。"]
    return "\n".join(md)


def english_body(md: str, j: dict) -> str:
    """头条版把「为什么不用 won 或 beat」这类公众号写法提示留着，发布前自己删。"""
    note = ("> 发布前：这是一份篮球英语讲解稿，粘到头条后核对英文原句出处；"
            "旧期写法的提示段落按需删掉。\n\n")
    # 首次发布：正文开头接一段中文栏目说明（取自 JSON，自写），不碰任何英文原句。
    if j.get("toutiao_first") and j.get("toutiao_intro"):
        note += f"> {j['toutiao_intro']}\n\n"
    return note + md


# ---------------------------------------------------------------- 写文件

def card_md(kind: str, label: str, titles, summary: str, tags: str,
            cover: str, body_md: str, note: str) -> str:
    return "\n".join([
        f"# 头条发布卡 · {label}", "",
        "## 标题候选（头条限 30 字）", numbered(titles), "",
        f"## 摘要\n{summary or '（头条会自动抓正文首句，可留空）'}", "",
        f"## 话题标签\n{tags}", "",
        f"## 封面（头条不认外链图，必须后台上传）\n{cover}", "",
        "## 发布前必做",
        "- [ ] 勾选「含有 AI 生成内容」（2025-09《AI生成合成内容标识办法》）",
        "- [ ] 正文里别留内部口径 / 旧期提示 / 写作骨架说明",
        f"- [ ] {note}" if note else "- [ ] 自己读一遍", "",
        "---", "", body_md, "",
    ])


def card_html(kind: str, body_html: str, warning: str = "") -> str:
    banner = ""
    if warning:
        banner = (f'<div style="border:1px solid #f59e0b;background:#fffbeb;'
                  f'padding:12px 14px;margin:0 0 20px;font-size:14px;'
                  f'line-height:1.7;color:#92400e;">{esc(warning)}</div>')
    return ("<div style=\"max-width:720px;margin:0 auto;font-family:"
            "-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC',"
            f"'Microsoft YaHei',sans-serif;color:{INK};\">"
            + banner + body_html + "</div>")


def write_article(slug: str, label: str, titles, summary: str, tags: str,
                  cover: str, body_md: str, body_html: str, note: str,
                  warning: str = "", extras=None) -> dict:
    (OUT / f"{slug}.md").write_text(
        card_md(slug, label, titles, summary, tags, cover, body_md, note), encoding="utf-8")
    (OUT / f"{slug}.html").write_text(card_html(slug, body_html, warning), encoding="utf-8")
    print(f"  {slug}.md / .html ｜ {len(titles)} 个标题候选")
    return {"slug": slug, "label": label, "titles": titles, "summary": summary,
            "tags": tags, "cover": cover, "note": note, "warning": warning,
            "extras": extras or []}


COPY_JS = """function copyIt(btn){var t=btn.parentNode.querySelector('.titles-text').innerText.trim();
if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t).then(function(){btn.textContent='已复制';setTimeout(function(){btn.textContent='复制'},1200)});}
else{var a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();document.execCommand('copy');document.body.removeChild(a);btn.textContent='已复制';setTimeout(function(){btn.textContent='复制'},1200);}}"""


def build_index(cards, meta: dict) -> None:
    body = []
    for idx, c in enumerate(cards, 1):
        titles = "".join(f"<li>{esc(t)}</li>" for t in c["titles"])
        extra_links = "".join(
            f'<br><a href="{href}" target="_blank">{esc(label)}</a>'
            for label, href in c.get("extras", []))
        body.append(f"""
        <section class="card">
          <div class="row"><span class="num">{idx}</span><h2>{esc(c['label'])}</h2>
            <span class="pill {'rec' if idx == 1 else 'opt'}">{'推荐 · 按既定定位' if idx == 1 else '可选 · 自己拿主意'}</span></div>
          <div class="titles-text">{titles}</div>
          <p><button class="btn" onclick="copyIt(this)">复制标题</button></p>
          <dl>
            <dt>标签</dt><dd>{esc(c['tags'])}</dd>
            <dt>封面</dt><dd><code>{esc(c['cover'])}</code>（本地文件，后台手动上传）</dd>
            <dt>正文</dt><dd><a href="{c['slug']}.html" target="_blank">{c['slug']}.html</a>
              · <a href="{c['slug']}.md" target="_blank">.md 复核</a>{extra_links}</dd>
            <dt>摘要</dt><dd>{esc(c['summary'][:120]) if c['summary'] else '（可留空，头条自动抓首句）'}</dd>
          </dl>
          <p class="hint">{esc(c['note'])}</p>
        </section>""")
    html_doc = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>头条号发布清单 · 一球不落</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f5f6f8;color:{INK};
font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif}}
.wrap{{max-width:900px;margin:0 auto;padding:28px 18px 60px}}
h1{{font-size:24px;margin:0 0 8px}}.sub{{color:{MUTED};font-size:14px;margin:0 0 22px}}
.warn{{background:#fffbeb;border:1px solid #fcd34d;color:#92400e;padding:14px 16px;
border-radius:8px;font-size:14px;line-height:1.8;margin:0 0 22px}}
.card{{background:#fff;border:1px solid {LINE};border-radius:10px;padding:18px 20px;margin:0 0 16px}}
.row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 12px}}
.num{{width:26px;height:26px;border-radius:50%;background:{ACCENT};color:#fff;
display:inline-flex;align-items:center;justify-content:center;font-size:14px;font-weight:700}}
h2{{font-size:17px;margin:0;flex:1}}.pill{{font-size:12px;padding:3px 9px;border-radius:20px}}
.rec{{background:#fef3c7;color:#92400e}}.opt{{background:#f3f4f6;color:{MUTED}}}
.titles-text{{font-size:15px;line-height:1.9}}.titles-text ul{{margin:0;padding-left:22px}}
.btn{{border:1px solid {ACCENT};background:#fff;color:{ACCENT};border-radius:6px;
padding:5px 12px;font-size:13px;cursor:pointer}}dl{{display:grid;grid-template-columns:56px 1fr;
gap:6px 10px;font-size:13px;margin:10px 0}}dt{{color:{MUTED}}}dd{{margin:0;line-height:1.7}}
code{{background:#f3f4f6;padding:1px 5px;border-radius:4px}}a{{color:#1d4ed8}}
.hint{{font-size:13px;color:{MUTED};margin:10px 0 0;line-height:1.7}}
.foot{{font-size:13px;color:{MUTED};line-height:1.9;margin-top:24px}}
</style></head><body><div class="wrap">
<h1>头条号发布清单 · 一球不落</h1>
<p class="sub">素材生成于 {esc(meta['now'])} ｜ 战报比赛日 {esc(meta['date'])} ｜ 全部文件在 <code>samples/头条/</code></p>
<div class="warn"><b>先看这三条：</b><br>
1. 既定定位是<b>只发今日主打那一场深读</b>；同一套战报搬过去会被头条判「批量同质化 / 模板化」降权，其余三篇发不发自己拿主意。<br>
2. 头条不给个人号发文接口，<b>只能打开 <code>mp.toutiao.com</code> 手动粘贴发布</b>；脚本不碰你的账号。<br>
3. 每篇都要勾<b>「含有 AI 生成内容」</b>；图片必须后台上传，头条不认外链。<br>
4. 今日主打是<b>写作卡不是成品</b>，正文得你自己写；原样粘骨架会踩模板化红线。</div>
{''.join(body)}
<p class="foot">发布顺序建议：每天只发第 1 篇。②③ 是本地栏目稿，头条规定「垂直度」，
三类混一个号算法不知道推给谁，真要发也建议分日、改写法。<br>
操作：点「复制标题」→ 打开对应 .html 全选复制 → 粘进头条编辑器 → 上传封面 → 勾 AI 声明 → 填标签 → 发布。<br>
修改标题候选或封面路径，直接编辑同目录的 <code>.md</code> 发布卡。</p>
</div><script>{COPY_JS}</script></body></html>"""
    (OUT / "头条发布清单.html").write_text(html_doc, encoding="utf-8")
    print(f"  清单 → {OUT / '头条发布清单.html'}")


# ---------------------------------------------------------------- 主流程

def main() -> None:
    ap = argparse.ArgumentParser(description="导出头条号发布素材（本地，不自动发布）")
    ap.add_argument("--offline", action="store_true", help="不联网，只用本地 docs/")
    ap.add_argument("--only", nargs="+", choices=("feature", "report", "english", "ncaa"),
                    help="只导出指定篇目")
    args = ap.parse_args()
    only = set(args.only) if args.only else None

    OUT.mkdir(parents=True, exist_ok=True)
    now = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    print("一球不落 · 头条号素材导出（本机，不自动发布）")
    print(f"北京现在 {now} ｜ 产物 → {OUT}")

    cards = []
    data = None
    fj = None
    feature_md = ""
    report_html = ""
    if only is None or only & {"feature", "report"}:
        raw = fetch("latest.json", args.offline)
        if not raw:
            print("  ! 没有 latest.json，战报与主打跳过（先跑 catchup.bat）")
        else:
            try:
                data = json.loads(raw)
            except Exception as exc:
                print(f"  ! latest.json 解析失败：{exc}")
                data = None
        raw_fj = fetch("feature.json", args.offline)
        if raw_fj:
            try:
                fj = json.loads(raw_fj)
            except Exception:
                pass
        fmd = fetch("feature.md", args.offline)
        if fmd:
            feature_md = fmd
            titles_feature._md = fmd
        # 战报头条版直接复用网页版正文：它本来就是全内联样式，重排只会越排越丑。
        raw_report = fetch("report.html", args.offline)
        if raw_report:
            report_html = raw_report

    date = data.get("game_date", "") if data else ""
    # 战报封面云端生成、不回写本地；导出时拉线上最新落到本地供后台上传。
    cover = fetch_cover(date, args.offline) if (data and (only is None or only & {"feature", "report"})) else ""

    # ① 今日主打（既定定位：头条只发这一篇）
    if (only is None or "feature" in only) and feature_md and data and fj:
        print("\n① 今日主打（推荐发）")
        titles = titles_feature(fj, data)
        summary = f"{data.get('headline', '')} · 单场深读"
        # feature.md 正文自带一行「封面：docs/cover.png」，那是云端旧路径；
        # 导出时替成本次实际用的本地新封面，避免发布卡里出现两个不一致的指向。
        body_md = feature_md.replace("docs/cover.png", cover)
        body_html = md_to_html(body_md)
        cards.append(write_article(
            f"今日主打-{date}", f"今日主打 · {date}", titles, summary,
            tags_for("feature", data), cover, body_md, body_html,
            "feature.md 是写作卡：开场可改改就用，四段骨架自己写满 800–1200 字。",
            "这是写作卡，不是成品正文。正文请自己写满 800–1200 字，别把下面这些内部说明原样发布。"))
    elif only is None or "feature" in only:
        print("\n① 今日主打：缺 feature.md / latest.json / feature.json，跳过")

    # ② 完整战报（可选）
    if (only is None or "report" in only) and data:
        print("\n② 完整战报（可选）")
        body_md = report_body(data)
        if report_html:
            try:
                body_html = report_web_body(report_html)
                print("  正文：复用网页版 report.html 的全内联排版")
            except Exception as exc:
                print(f"  ! 网页版正文解析失败（{exc}），回退速览版")
                body_html = md_to_html(body_md)
        else:
            body_html = md_to_html(body_md)
        cards.append(write_article(
            f"战报-{date}", f"完整战报 · {date}", titles_report(data),
            data.get("lead", ""), tags_for("report", data), cover,
            body_md, body_html,
            "正文已换成网页版排版；走势图是外链，头条可能不收，需在编辑器里手动上传本地图。按既定定位仍不建议整篇搬。",
            "按项目既定定位，头条号不建议搬完整战报（批量同质化会降权）。发前请改写开头、别和公众号版雷同。"))

    # ③ 每日篮球英语（可选）
    if only is None or "english" in only:
        print("\n③ 每日篮球英语（可选）")
        jsons = sorted((p for p in SAMPLES.glob("每日英语-*.json")
                        if re.search(r"(\d+)$", p.stem)),
                       key=lambda p: int(re.search(r"(\d+)$", p.stem).group(1)))
        if not jsons or not jsons[-1].with_suffix(".md").exists():
            print("  跳过：没有排好版的每日篮球英语 md（先跑 columns.bat）")
        else:
            src = jsons[-1]
            no = re.search(r"(\d+)$", src.stem).group(1)
            j = json.loads(src.read_text(encoding="utf-8"))
            first = bool(j.get("toutiao_first"))
            body_md = english_body(src.with_suffix(".md").read_text(encoding="utf-8"), j)
            label = (f"每日篮球英语 · 第 {no} 期（头条首次发布）" if first
                     else f"每日篮球英语 · 第 {no} 期")
            note = ("头条首次发布：标题已换开篇口吻，正文开头有栏目说明（自写中文）。"
                    if first else "英文原句最多 1–2 句并标 ESPN / AP；中文讲解与例句必须自写。")
            cards.append(write_article(
                f"每日英语-{no}", label, titles_english(j),
                j.get("summary", ""), tags_for("english", j=j),
                f"brand/covers/02-每日英语-800x800.png", body_md,
                md_to_html(body_md), note, ""))

    # ④ 留洋周报（可选）
    if only is None or "ncaa" in only:
        print("\n④ 中国球员留洋追踪（可选）")
        src = SAMPLES / "中国球员留洋-样例.md"
        if not src.exists():
            print("  跳过：没有 samples/中国球员留洋-样例.md（先跑 columns.bat）")
        else:
            body_md = src.read_text(encoding="utf-8")
            day = re.search(r"(\d{4})\s*年\s*(\d+)\s*月\s*(\d+)\s*日", body_md)
            tag = (f"{day.group(1)}-{int(day.group(2)):02d}-{int(day.group(3)):02d}"
                   if day else "latest")
            slug = f"中国球员留洋-{tag}"
            # 头条编辑器会洗掉公众号版的 section / 背景色 / 左边框 / 圆角徽章；
            # 主版改用「文字装饰」：▍章节 / ◆日期 / 【评级】/ 可见分隔线 / ｜对齐，
            # 全是纯文字，头条一定保留。再附一份最朴素的纯文本兜底。
            decorated_md = decorate_ncaa_md(body_md)
            plain_html = f"{slug}-纯文本版.html"
            plain_txt = f"{slug}-纯文本版.txt"
            (OUT / plain_html).write_text(
                card_html("ncaa", simple_md_to_html(body_md),
                          "这份最朴素：只有段落 + 加粗，粘到任何编辑器都不会跑版。想要点层次回到主版。"),
                encoding="utf-8")
            (OUT / plain_txt).write_text(simple_txt(body_md), encoding="utf-8")
            cards.append(write_article(
                slug, f"中国球员留洋追踪 · {tag}",
                titles_ncaa(body_md), "按固定名单全员列出，按场次汇总。",
                tags_for("ncaa"), f"brand/covers/03-中国球员留洋-800x800.png",
                body_md, md_to_html(decorated_md),
                "区间取美国上周一—上周日，别写成赛季场均；页面不放内部口径。主版用 ▍◆【】｜ 做层次，颜色 / 边框被头条洗掉属正常；更保守可用纯文本版。",
                "", extras=[("纯文本版（最保守）", plain_html), ("纯文本 .txt", plain_txt)]))

    if not cards:
        print("\n没有产出任何一篇。先把战报 / 栏目稿跑出来，再执行本脚本。")
        return
    build_index(cards, {"now": now, "date": date or "—"})
    print("\n下一步：打开 samples/头条/头条发布清单.html → 复制标题 → 打开正文 .html 全选复制")
    print("→ 粘进 mp.toutiao.com → 上传封面 → 勾「含有 AI 生成内容」→ 填标签 → 发布。")
    print("全程不碰账号、不接云端、不建定时任务。")


if __name__ == "__main__":
    main()
