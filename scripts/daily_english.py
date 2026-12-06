#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日篮球英语 · 一期内容 → 两种产物（本地原型，不接 GitHub Actions）。

  *.json  本期内容（人写：选词、原句、讲解、例句）
  *.md    纯文本，本地复核用
  *.html  内联样式富文本，浏览器打开后全选复制，直接粘进公众号编辑器
          （微信会丢 class / <style>，所以样式全部写成 style=""，不用外部 CSS）

栏目配色（用户 2026-11-09 定：三篇富文本同一套色太疲劳，各用一套）：
  A 战报头条 = 皮棕 / 橙   （账号主色，scripts/fetch_nba.py + docs/cover.png，不动）
  B 每日篮球英语 = 靛蓝 / 书卷蓝（本文件 + brand/covers/02-每日英语-*.png，文件名沿用旧名）
  C 留洋周报 = 松绿       （scripts/ncaa_cn.py + brand/covers/03-*.png）
评级六档的语义色是另一层，三篇共用同一套，不随栏目主题变（夯永远是红的）。

栏目名沿革：2026-11-08 由「每日 NBA 英语」改为「每日英语」，2026-11-25
再由用户改为「每日篮球英语」（生成稿里的中文栏目名同步改；文件名、头图
英文副标 ONE WORD A DAY 保持不动）。

用法：
  python scripts/daily_english.py samples/每日英语-001.json
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

# --- 栏目 B · 书卷蓝（学习 / 清透）-------------------------------------------
# 2026-11-09 用户「英语的蓝色有点深」：主色由 #2c4a7c 提亮到 #3f70ab。
# 白字压在 MAIN 上的对比度约 5.1:1，仍过 WCAG AA；正文 INK 保持深色不动，
# 只提亮色块与次级文字，避免整篇发闷又不牺牲可读性。
MAIN = "#3f70ab"       # 主色：章节竖条、品牌徽章、例句编号
ACCENT = "#5586c6"     # 强调：词、项目符号、口诀块边框
SOFT = "#f4f8fd"       # 浅底：摘要条、原句引用块
SOFT_2 = "#eef5fd"     # 更浅的底：对照卡、例句卡
SOFT_3 = "#e6f0fb"     # 口诀块底
DEEP = "#2b4a75"       # 深字：标题性文字
INK = "#1b2740"        # 正文（保持深色，保证长时间阅读）
MID = "#66799a"        # 次级说明
DIM = "#8f9bb0"        # 弱化
FAINT = "#b0b9c8"      # 页脚
LINE = "#e7edf6"       # 分隔线
RULE = "#cddcf0"       # 卡片左边框
FONT = "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif"


def esc(s) -> str:
    return html.escape(str(s), quote=False)


def inline(s: str) -> str:
    """把 **强调** 和 `词` 转成微信编辑器认得的内联样式。"""
    out = esc(s)
    strong = f'<strong style="color:{ACCENT};font-weight:bold;">'
    out = re.sub(r"\*\*(.+?)\*\*", strong + r"\1</strong>", out)
    out = re.sub(r"`(.+?)`",
                 f'<code style="background:{SOFT_2};color:{DEEP};font-size:14px;'
                 f'padding:1px 5px;border-radius:3px;">' + r"\1</code>", out)
    return out


def section(title: str) -> str:
    return (f'<div style="margin:28px 0 12px;padding-left:11px;'
            f'border-left:4px solid {MAIN};font-size:19px;'
            f'font-weight:bold;color:{INK};">{esc(title)}</div>')


def para(s: str) -> str:
    return f'<div style="font-size:16px;line-height:1.9;margin:8px 0;">{inline(s)}</div>'


def bullet(s: str) -> str:
    return (f'<div style="font-size:16px;line-height:1.9;margin:5px 0 5px 4px;">'
            f'<span style="color:{ACCENT};font-weight:bold;margin-right:8px;">·</span>'
            f'{inline(s)}</div>')


def sec(d: dict) -> dict:
    """各段标题。新闻期用默认；词库期（mode=lexicon）换一套。

    12-05 加：词库期讲的是词本身的来历，没有「当天发生了什么」，也没有从
    新闻里摘的原句，标题照搬会驴唇不对马嘴，所以让 JSON 自带标题。
    """
    if d.get("mode") == "lexicon":
        return {"origin": d.get("sec_origin", "这个词从哪来"),
                "cn": d.get("sec_cn", "中文里怎么叫它"),
                "quote": d.get("sec_quote", "例句"),
                "meaning": d.get("sec_meaning", "它到底是什么意思"),
                "why": d.get("why_title", "")}
    return {"origin": d.get("sec_origin", "今天发生了什么"),
            "cn": d.get("sec_cn", "中文里怎么叫它"),
            "quote": d.get("sec_quote", "原句"),
            "meaning": d.get("sec_meaning", "这个词在这里是什么意思"),
            "why": d.get("why_title", "为什么不用 won 或 beat")}


# ---------------------------------------------------------------- Markdown

def render_md(d: dict) -> str:
    no = f"{int(d['no']):03d}"
    S = sec(d)
    out = [
        f"# 每日篮球英语 {no} · {d['title']}",
        "",
        f"> {d['date_label']} ｜ 一球不落 · 每日篮球英语",
        f"> 摘要：{d['summary']}",
        "",
        "## " + S["origin"],
        "",
        d["context_lead"],
        "",
    ]
    out += [f"- {b}" for b in d["context_bullets"]] + ["", d["context_close"], ""]
    if d.get("cn_link"):
        out += ["## " + S["cn"], ""] + [p for p in d["cn_link"]] + [""]
    out += [
        "## " + S["quote"],
        "",
        f"> {d['quote']}",
        f"> —— {d['quote_source']}",
        "",
    ]
    if d.get("other_quotes"):
        out += ["另外两处是：", ""]
        out += [f'- "{q.get("en") or ""}"（{q.get("cn") or ""}）'
                for q in d["other_quotes"] if isinstance(q, dict)] + [""]
    out += [
        "## " + S["meaning"],
        "",
        d["meaning"],
        "",
    ]
    if d.get("contrast_intro"):
        out += [d["contrast_intro"], ""]
    if d.get("contrast"):
        out += ["| 用法 | 意思 | 例子 |", "| --- | --- | --- |"]
        out += [f'| {c.get("usage") or ""} | **{c.get("cn") or ""}** | {c.get("example") or ""} |'
                for c in d["contrast"] if isinstance(c, dict)]
        out += [""]
    out += [p for p in d.get("extra") or []] + [""]
    # 001 期讲的是 hold off（替代 won / beat），标题写死了；之后每期换词，
    # 让 JSON 自带 why_title，缺省仍回落到原来的那句，旧稿重排不受影响。
    if d.get("why"):
        out += ["## " + S["why"], ""] + [p for p in d["why"]] + [""]
    out += ["## 配套例句", ""]
    for i, e in enumerate(d.get("examples") or [], 1):
        if not isinstance(e, dict) or not str(e.get("en") or "").strip():
            continue
        out += [f'{i}. **{e.get("tag") or ""}**：{e["en"]}', f'   {e.get("cn") or ""}']
    out += [
        "",
        "## 一句话记住",
        "",
        d["takeaway"],
        "",
        d["closing"],
        "",
        "---",
        "",
        f"*{d['source_note']} {d['disclaimer']}*",
        "",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------- 富文本 HTML

def render_html(d: dict) -> str:
    no = f"{int(d['no']):03d}"
    S = sec(d)
    p: list[str] = [
        f'<div style="max-width:680px;margin:0 auto;padding:16px 16px 30px;background:#ffffff;'
        f'font-family:{FONT};color:{INK};font-size:16px;line-height:1.75;">',
        f'<div style="margin-bottom:6px;">'
        f'<span style="display:inline-block;background:{MAIN};color:#ffffff;'
        f'font-size:13px;font-weight:bold;padding:2px 9px;border-radius:3px;">球不落</span>'
        f'<span style="color:{FAINT};font-size:13px;margin-left:9px;">'
        f'每日篮球英语 · 第 {no} 期 · {esc(d["date_label"])}</span></div>',
        f'<div style="font-size:25px;font-weight:bold;color:{INK};letter-spacing:1px;'
        f'margin-top:10px;line-height:1.45;">{esc(d["title"])}</div>',
        f'<div style="background:{SOFT};border-left:4px solid {MAIN};'
        f'padding:10px 14px;margin:16px 0 8px;border-radius:3px;'
        f'font-size:14px;color:{DEEP};line-height:1.8;">{esc(d["summary"])}'
        f'<span style="color:{ACCENT};font-weight:bold;margin-left:8px;">'
        f'{esc(d["word"])}</span></div>',
    ]

    p += [section(S["origin"]), para(d["context_lead"])]
    p += [bullet(b) for b in d["context_bullets"]]
    p += [para(d["context_close"])]

    # 12-05 用户要求：词库期加一段讲中文里怎么叫它（台湾读法、香港译名、
    # 两岸译名分歧）。新闻期没有这个字段，整块自然跳过，旧稿不受影响。
    if d.get("cn_link"):
        p += [section(S["cn"])] + [para(x) for x in d["cn_link"]]

    p += [section(S["quote"]),
          f'<div style="background:{SOFT};border-left:4px solid {MAIN};'
          f'padding:12px 16px;margin:10px 0;border-radius:3px;">'
          f'<div style="font-size:17px;line-height:1.9;color:{INK};">{inline(d["quote"])}</div>'
          f'<div style="font-size:12px;color:{DIM};margin-top:8px;">'
          f'—— {esc(d["quote_source"])}</div></div>']
    if d.get("other_quotes"):
        p.append(f'<div style="font-size:13px;color:{DIM};margin:12px 0 4px;">另外两处是：</div>')
        for q in d["other_quotes"]:
            p.append(
                f'<div style="font-size:15px;line-height:1.9;margin:3px 0 3px 4px;">'
                f'<span style="color:{ACCENT};font-weight:bold;margin-right:8px;">·</span>'
                f'“{inline(q["en"])}”'
                f'<span style="color:{DIM};font-size:13px;">（{esc(q["cn"])}）</span></div>'
            )

    p += [section(S["meaning"]), para(d["meaning"])]
    if d.get("contrast_intro"):
        p += [para(d["contrast_intro"])]
    for c in d.get("contrast") or []:
        if not isinstance(c, dict):
            continue
        p.append(
            f'<div style="background:{SOFT_2};border-left:3px solid {RULE};'
            f'padding:9px 13px;margin:8px 0;border-radius:3px;">'
            f'<div style="font-size:15px;font-weight:bold;color:{INK};">{esc(c.get("usage") or "")}'
            f'<span style="color:{ACCENT};font-size:14px;margin-left:9px;">'
            f'{esc(c.get("cn") or "")}</span></div>'
            f'<div style="font-size:14px;color:{MID};margin-top:3px;">'
            f'{esc(c.get("example") or "")}</div></div>'
        )
    p += [para(x) for x in d.get("extra") or []]

    if d.get("why"):
        p += [section(S["why"])] + [para(x) for x in d["why"]]

    p += [section("配套例句")]
    for i, e in enumerate(d.get("examples") or [], 1):
        # 12-06 云端踩过：模型偶尔漏写例句的中文译文字段，这里硬索引直接
        # KeyError 把排版整个崩掉（稿子已写好却发不出去）。一律 get 兜底，
        # 缺英文的整条跳过，缺中文的空着——渲染层不能成为发布成败的单点。
        if not isinstance(e, dict) or not str(e.get("en") or "").strip():
            continue
        p.append(
            f'<div style="background:{SOFT_2};padding:10px 14px;margin:8px 0;border-radius:3px;">'
            f'<div style="font-size:15px;line-height:1.85;">'
            f'<span style="display:inline-block;background:{MAIN};color:#ffffff;'
            f'font-size:12px;font-weight:bold;padding:0 7px;border-radius:3px;'
            f'margin-right:8px;">{i} · {esc(e.get("tag") or "")}</span>{esc(e["en"])}</div>'
            f'<div style="font-size:14px;color:{MID};margin-top:4px;">'
            f'{esc(e.get("cn") or "")}</div></div>'
        )

    p += [
        section("一句话记住"),
        f'<div style="background:{SOFT_3};border-left:4px solid {ACCENT};'
        f'padding:12px 16px;margin:10px 0 18px;border-radius:3px;'
        f'font-size:17px;font-weight:bold;color:{DEEP};line-height:1.8;">'
        f'{inline(d["takeaway"])}</div>',
        f'<div style="font-size:15px;color:{MID};margin:14px 0 22px;">{esc(d["closing"])}</div>',
        f'<div style="font-size:12px;color:{FAINT};line-height:1.8;'
        f'border-top:1px solid {LINE};padding-top:12px;">'
        f'{esc(d["source_note"])} {esc(d["disclaimer"])}</div>',
        '</div>',
    ]
    body = "\n".join(p)
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>每日篮球英语 {no}</title></head>"
            "<body style=\"margin:0;padding:0;background:#ffffff;\">\n" + body + "\n</body></html>\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="本期内容 JSON 路径")
    ap.add_argument("--no-md", action="store_true", help="只出 HTML")
    args = ap.parse_args()

    src = Path(args.source)
    d = json.loads(src.read_text(encoding="utf-8"))
    h = src.with_suffix(".html")
    h.write_text(render_html(d), encoding="utf-8")
    print(f"[写入] {h}")
    if not args.no_md:
        m = src.with_suffix(".md")
        m.write_text(render_md(d), encoding="utf-8")
        print(f"[写入] {m}")


if __name__ == "__main__":
    main()
