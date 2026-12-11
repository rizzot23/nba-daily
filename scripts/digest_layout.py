#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ESPN 文摘 · 一期内容 → 两种产物（本机与云端共用，不依赖公众号）。

  *.json  本期内容（抓取 + 模型写，人工可改）
  *.md    纯文本，本地复核 + 站点正文来源
  *.html  内联样式富文本（公众号要复制时也能用，样式全部写 style=""）

栏目配色（第四套，2026-12-03 定）：紫。前三套是战报橙红 / 英语书卷蓝 / 留洋松绿，
第四套不能撞色，选偏冷的紫：紫在纸色底上够深、白字压得住，也不至于和蓝色混。
评级六档的语义色不参与，三篇共用那套。

形态（用户 2026-12-03 拍板「摘段 + 中文解读」）：
每期只摘 1–3 段英文原文（逐字不改），每段配一段**自写的**中文解读——
讲这段在说什么、点出两三个表达，不做逐句翻译。中文是评论，不是译文，
这是能不能算「适当引用」的分界线。

用法：
  python scripts/digest_layout.py samples/ESPN文摘-001.json
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

# --- 栏目 D · 紫（阅读 / 摘录）----------------------------------------------
MAIN = "#5b4a8a"       # 主色：章节竖条、徽章、期号
ACCENT = "#7a63ad"     # 强调：加粗的表达、项目符号
SOFT = "#f7f5fc"       # 浅底：摘要条、英文引用块
SOFT_2 = "#f2eefa"     # 更浅：关键表达卡
SOFT_3 = "#ece7f8"     # 口诀块
DEEP = "#43356b"       # 标题性文字
INK = "#1f1b2d"        # 正文
MID = "#6f6785"        # 次级说明
DIM = "#8d86a0"        # 弱化
FAINT = "#a9a3b6"      # 页脚
LINE = "#ebe7f4"       # 分隔线
RULE = "#d9d1ec"       # 卡片左边框
SERIF = "Georgia,'Times New Roman','Songti SC',serif"
FONT = "-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif"


def esc(s) -> str:
    return html.escape(str(s), quote=False)


def bold_keys(text: str, keys: list[dict], color: str) -> str:
    """把英文原段里命中的表达包 <strong>。只加标签，一个字都不改原文。

    衬线体里单纯加粗不够跳，所以再垫一层淡紫底：读者扫一眼就知道该看哪几个词。
    """
    out = esc(text)
    for k in keys:
        t = str(k.get("text") or "").strip()
        if not t:
            continue
        pat = re.escape(esc(t))
        out = re.sub(
            pat,
            f'<strong style="color:{color};font-weight:bold;'
            f'background:rgba(122,99,173,.16);padding:0 2px;border-radius:2px;">\\g<0></strong>',
            out, count=1, flags=re.I)
    return out


def inline_cn(s: str) -> str:
    """中文解读里的 **强调** 与 `词` → 内联样式。"""
    out = esc(s)
    out = re.sub(r"\*\*(.+?)\*\*",
                 f'<strong style="color:{ACCENT};font-weight:bold;">\\1</strong>', out)
    out = re.sub(r"`(.+?)`",
                 f'<code style="background:{SOFT_2};color:{DEEP};font-size:14px;'
                 f'padding:1px 5px;border-radius:3px;">\\1</code>', out)
    return out


def section(title: str) -> str:
    return (f'<div style="margin:30px 0 12px;padding-left:11px;'
            f'border-left:4px solid {MAIN};font-size:19px;'
            f'font-weight:bold;color:{INK};">{esc(title)}</div>')


# ---------------------------------------------------------------- Markdown

def render_md(d: dict) -> str:
    no = f"{int(d['no']):03d}"
    out = [
        f"# ESPN 文摘 {no} · {d['title']}",
        "",
        f"> {d['date_label']} ｜ 一球不落 · ESPN 文摘",
        f"> 摘要：{d['summary']}",
        f"> 原文：{d['source_title']}（{d['source_byline']}，{d['source_date']}）{d['source_url']}",
        "",
    ]
    tn = d.get("title_note") or {}
    if tn.get("points"):
        out += ["### 标题解析", ""]
        if tn.get("read"):
            out += [tn["read"], ""]
        out += [f"- **{pt['text']}**（{pt.get('kind') or '词义'}）：{pt['note']}"
                for pt in tn["points"]]
        out += [""]
    out += [
        "## 为什么挑这篇",
        "",
        d["why"],
        "",
    ]
    for i, pair in enumerate(d["pairs"], 1):
        out += [f"## 原文摘录 {i}", "", f"> {pair['en']}", "", pair["cn"], ""]
        if pair.get("keys"):
            out += ["关键表达：", ""]
            out += [f"- **{k['text']}**：{k['note']}" for k in pair["keys"]]
            out += [""]
    out += [
        "## 一句话带走",
        "",
        d["takeaway"],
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
    p: list[str] = [
        f'<div style="max-width:680px;margin:0 auto;padding:16px 16px 30px;background:#ffffff;'
        f'font-family:{FONT};color:{INK};font-size:16px;line-height:1.75;">',
        f'<div style="margin-bottom:6px;">'
        f'<span style="display:inline-block;background:{MAIN};color:#ffffff;'
        f'font-size:13px;font-weight:bold;padding:2px 9px;border-radius:3px;">球不落</span>'
        f'<span style="color:{FAINT};font-size:13px;margin-left:9px;">'
        f'ESPN 文摘 · 第 {no} 期 · {esc(d["date_label"])}</span></div>',
        f'<div style="font-size:25px;font-weight:bold;color:{INK};letter-spacing:1px;'
        f'margin-top:10px;line-height:1.45;">{esc(d["title"])}</div>',
        f'<div style="background:{SOFT};border-left:4px solid {MAIN};'
        f'padding:10px 14px;margin:16px 0 8px;border-radius:3px;'
        f'font-size:14px;color:{DEEP};line-height:1.8;">{esc(d["summary"])}</div>',
        # 出处：文章标题 + 作者 + 日期 + 原文链接。署名是「适当引用」的必备项，别省。
        # 12-11 用户：标题那行太小太灰，不够醒目。改成一块浅灰卡片——小字标签
        # 「原文 · ESPN」点明来源，英文标题用衬线体 18px 加粗，跟下面正文的英文
        # 引用块同一套字体，读起来是一篇报道的抬头，而不是一行脚注。
        f'<div style="margin:14px 0 8px;padding:11px 14px 10px;background:#f8f7fa;'
        f'border:1px solid {LINE};border-radius:4px;">'
        f'<div style="font-size:11px;color:{MAIN};letter-spacing:.12em;font-weight:bold;'
        f'margin-bottom:5px;">原文 · ESPN</div>'
        f'<div style="font-family:{SERIF};font-size:18px;font-weight:bold;color:{INK};'
        f'line-height:1.5;letter-spacing:.2px;">{esc(d["source_title"])}</div>'
        f'<div style="font-size:12.5px;color:{MID};line-height:1.85;margin-top:5px;">'
        f'{esc(d["source_byline"])} ｜ {esc(d["source_date"])}</div>'
        f'<div style="font-size:12px;line-height:1.75;margin-top:1px;">'
        f'<a href="{esc(d["source_url"])}" style="color:{MAIN};text-decoration:none;'
        f'border-bottom:1px solid {RULE};">{esc(d["source_url"])}</a></div></div>',
    ]

    # 标题解析：紧贴原文链接下方。ESPN 的标题本身就有一堆可讲的写法（省略冠词和
    # be 动词、用现在时讲过去、不定式表结果），专开一块讲比塞进摘要里清楚。
    tn = d.get("title_note") or {}
    if tn.get("points"):
        # 每条两行：上行「短语 + 标签」，下行中文解释。挤成一行时短语和解释糊
        # 在一起（尤其 The sharpshooter\'s journey 这种长词），读起来像流水账。
        rows = "".join(
            f'<div style="font-size:14px;line-height:1.75;margin:9px 0;">'
            f'<span style="font-family:{SERIF};color:{DEEP};font-weight:bold;'
            f'font-size:15px;">{esc(pt["text"])}</span>'
            f'<span style="display:inline-block;background:{SOFT_2};color:{MAIN};'
            f'font-size:11px;line-height:1.65;padding:0 6px;border-radius:3px;'
            f'margin-left:8px;vertical-align:1px;">{esc(pt.get("kind") or "词义")}</span>'
            f'<div style="color:{MID};margin-top:1px;">{inline_cn(pt["note"])}</div></div>'
            for pt in tn["points"])
        read_html = (f'<div style="font-size:14.5px;line-height:1.85;color:{DEEP};'
                     f'margin:2px 0 5px;">{inline_cn(tn["read"])}</div>'
                     if tn.get("read") else "")
        p.append(
            f'<div style="background:#fbfaff;border:1px solid {LINE};border-radius:4px;'
            f'padding:12px 14px;margin:12px 0 4px;">'
            f'<div style="font-size:12px;color:{MAIN};letter-spacing:.1em;font-weight:bold;'
            f'margin-bottom:6px;">标题解析 · TITLE DECODE</div>'
            f'{read_html}{rows}</div>')

    p += [section("为什么挑这篇"),
          f'<div style="font-size:16px;line-height:1.9;margin:8px 0;">{inline_cn(d["why"])}</div>']

    for i, pair in enumerate(d["pairs"], 1):
        p += [section(f"原文摘录 {i}")]
        p.append(
            f'<div style="background:{SOFT};border-left:4px solid {MAIN};'
            f'padding:14px 16px;margin:10px 0 12px;border-radius:3px;'
            f'font-family:{SERIF};font-size:16.5px;line-height:1.85;color:{INK};">'
            f'{bold_keys(pair["en"], pair.get("keys") or [], DEEP)}</div>')
        p.append(
            f'<div style="font-size:16px;line-height:1.9;margin:8px 0;">{inline_cn(pair["cn"])}</div>')
        keys = pair.get("keys") or []
        if keys:
            boxes = "".join(
                f'<div style="font-size:14px;line-height:1.8;margin:6px 0;">'
                f'<span style="font-family:{SERIF};color:{DEEP};font-weight:bold;">'
                f'{esc(k["text"])}</span>'
                f'<span style="color:{MID};">　{inline_cn(k["note"])}</span></div>'
                for k in keys)
            p.append(
                f'<div style="background:{SOFT_2};border-radius:4px;'
                f'padding:10px 14px;margin:10px 0 4px;">'
                f'<div style="font-size:12px;color:{DIM};letter-spacing:.08em;'
                f'margin-bottom:4px;">KEY PHRASES</div>{boxes}</div>')

    p += [
        section("一句话带走"),
        f'<div style="background:{SOFT_3};border-left:4px solid {ACCENT};'
        f'padding:12px 16px;margin:10px 0 18px;border-radius:3px;'
        f'font-size:17px;font-weight:bold;color:{DEEP};line-height:1.8;">'
        f'{inline_cn(d["takeaway"])}</div>',
        f'<div style="font-size:12px;color:{FAINT};line-height:1.8;'
        f'border-top:1px solid {LINE};padding-top:12px;">'
        f'{esc(d["source_note"])} {esc(d["disclaimer"])}</div>',
        '</div>',
    ]
    body = "\n".join(p)
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>ESPN 文摘 {no}</title></head>"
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
