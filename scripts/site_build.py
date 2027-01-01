#!/usr/bin/env python3
"""球不落 · 三栏目静态站生成器

用法：
  python scripts/site_build.py                  # 生成本地站点到 site/
  python scripts/site_build.py --offline        # 不拉线上，用本地 docs/ 的战报
  python scripts/site_build.py --out docs       # 生成到 docs/，给 GitHub Pages 用
  python scripts/site_build.py --publish        # 生成后执行 site.config.json 里的 publish_command

两种落点：
  · site/  —— 本地预览，双击 site/index.html 就能看。
  · docs/  —— 仓库 Pages 源就是 main /docs，生成到这里后随战报一起 push，
              Pages 自动重建整站，比赛后不用本机参与（见 daily-report.yml）。
             --offline 时用刚生成好的 docs/report.html 与 docs/charts，正好是最新一期。

只写文件、不整目录删除，docs/ 里已有的战报产物（report.html / publish.html / latest.json 等）
一律保留。本机手动触发，不建定时任务，也不碰公众号 / 微信账号。
"""
from __future__ import annotations

import argparse
import hashlib
import html as htmlmod
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SAMPLES = ROOT / "samples"
BRAND = ROOT / "brand"
SCRIPTS = ROOT / "scripts"
ARCHIVE = SAMPLES / "archive"

BASE = "https://rizzot23.github.io/nba-daily/"
# 需要统一成 LF 的文本文件类型（生成物里只有这几种；charts/ 下的 png 是二进制，别碰）
LF_EXTS = {".html", ".htm", ".xml", ".txt", ".json", ".css", ".js"}

# 线上正式域名：canonical / og:url / sitemap / robots 都用它。
# main() 读到 site.config.json 的 base_url 时会覆盖。
SITE_BASE = "https://nba.20120122.xyz"
# GoatCounter 前端埋点（2026-12-15 用户定）：无 Cookie，只统计执行了 JS 的浏览器访问。
# 全站统一从 <head> 注入；历史战报页等不重写的页面由 build 末尾的 inject_analytics 补上，
# 判断标记是 data-goatcounter，重复重建不会叠加。
GOATCOUNTER_CODE = "20120122"
# 12-17 排查：gc.zgo.at 在国内 DNS 被污染（解析到 Facebook 段 IP，直连超时），
# 官方 count.js 加载不了 → 全站 0 访问。改为把脚本放进本站 assets/count.js
# 同源加载；计数仍 POST 到 20120122.goatcounter.com/count（该域名国内可直连）。
try:
    COUNT_VER = hashlib.sha1((SCRIPTS / "count.js").read_bytes()).hexdigest()[:8]
except Exception:
    COUNT_VER = "1"


def analytics_snippet(prefix: str = "") -> str:
    return (f'<script data-goatcounter="https://{GOATCOUNTER_CODE}.goatcounter.com/count" '
            f'async src="{prefix}assets/count.js?v={COUNT_VER}"></script>')

COL = {
    "report":  {"name": "战报", "short": "战报", "full": "NBA 数据战报", "color": "#c2410c",
                "desc": "每天一份。焦点球星、评级、关键回合和走势图，只写场上发生的事。"},
    "english": {"name": "每日篮球英语", "short": "英语", "full": "每日篮球英语", "color": "#3f70ab",
                "desc": "从当天的比赛里捡一个用得上的词句。"},
    "ncaa":    {"name": "中国球员留洋追踪", "short": "留洋", "full": "中国球员留洋追踪", "color": "#1f6b58",
                "desc": "NCAA D1、美国高中、NJCAA。固定名单全员在列，按场次汇总。"},
    "digest":  {"name": "ESPN 文摘", "short": "文摘", "full": "ESPN 文摘", "color": "#5b4a8a",
                "desc": "每天从 ESPN 的 NBA 报道里选一篇，讲清在说什么。"},
}
ORDER = ["report", "english", "digest", "ncaa"]
# 页脚联系邮箱（12-05 用户要求加回；之前「页脚不挂联系方式」的口径作废）
MAIL = "rizzot@163.com"
# 12-25 用户定：页脚邮箱由居中改居左，同一行居右加主引导页（20120122.xyz）链接。
# 新页面走 page() 模板，所有输出页（含历史页/孤儿页）由 normalize_footer() 统一补齐。
# GUIDE_LINK 是根域，rebase_legacy_domain() 改写旧根域地址时必须先把它挡住。
GUIDE_URL = "https://20120122.xyz/"
GUIDE_LINK = f'<a href="{GUIDE_URL}">20120122.xyz</a>'
FOOT_BOTTOM = (
    '  <div class="foot-bottom">\n'
    f'    <span>联系邮箱 · <a href="mailto:{MAIL}">{MAIL}</a></span>\n'
    f'    <span>{GUIDE_LINK}</span>\n'
    '  </div>'
)
OLD_FOOT_MAIL = (
    '  <span class="foot-mail">联系邮箱 · <a href="mailto:rizzot@163.com">'
    'rizzot@163.com</a></span>'
)
NAV = [("", "首页"), ("report/", "战报"), ("english/", "英语"),
       ("digest/", "文摘"), ("ncaa/", "留洋")]
# 样式表加内容指纹：Pages 的 CSS 带 10 分钟缓存，改了样式不加版本号，
# 回到站上的读者还会看到旧样式（12-02 就被这个坑过一次）。
try:
    CSS_VER = hashlib.sha1((SCRIPTS / "site_style.css").read_bytes()).hexdigest()[:8]
except Exception:
    CSS_VER = "1"
# 字标图同理：12-05 换了新版字标，PNG 文件名没变，加指纹才不会让读者
# continue 看到缓存里的旧三字款。
try:
    LOGO_VER = hashlib.sha1((BRAND / "wordmark-a.png").read_bytes()).hexdigest()[:8]
except Exception:
    LOGO_VER = "1"
# 站点图标同理：12-05 从方形改圆，文件名仍是 favicon.png，
# 浏览器对 favicon 的缓存特别顽固（有的版本不看 max-age，直接按 URL 记住），
# 不加指纹读者标签页里会一直挂着旧方块。
try:
    ICON_VER = hashlib.sha1((BRAND / "icon-round.png").read_bytes()).hexdigest()[:8]
except Exception:
    ICON_VER = "1"


def nav_html(active: str, prefix: str) -> str:
    """全站唯一的导航渲染处。任何页面（含历史页、工具页）都从这里取，别各写一套。"""
    parts = []
    for href, label in NAV:
        key = href.rstrip("/")
        on = (key == active) or (not href and not active)
        attr = ' class="on" aria-current="page"' if on else ""
        # 首页不能输出 href=""：空值在 subscribe.html 这类根目录页上等于「刷新当前页」，
        # 点了像没反应（12-02 用户反馈）。统一指到 index.html。
        target = prefix + (href or "index.html")
        parts.append(f'<a href="{target}"{attr}>{label}</a>')
    return "".join(parts)


def esc(s: str) -> str:
    return htmlmod.escape(str(s or ""), quote=True)


def fetch_bytes(name: str, offline: bool) -> bytes | None:
    local = DOCS / name
    if not offline:
        try:
            req = urllib.request.Request(
                BASE + name + "?t=" + str(int(time.time())),
                headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
            return urllib.request.urlopen(req, timeout=20).read()
        except Exception:
            pass
    return local.read_bytes() if local.exists() else None


def fetch_text(name: str, offline: bool) -> str | None:
    raw = fetch_bytes(name, offline)
    return raw.decode("utf-8", "replace") if raw else None


def tag_tables_for_mobile(s: str) -> str:
    """站点专用：给比分表 / 球员数据表打上 class，便于窄屏调间距。

    稿件正文是全内联样式（公众号要整段复制），所以只能在**站点这一份副本**上
    加 class 属性，不改任何视觉声明。公众号版用原始稿件，不受影响。
    """
    marks = []
    for m in re.finditer(r"<table\b", s):
        end = s.find("</table>", m.end())
        if end == -1:
            continue
        chunk = s[m.end():end]
        # 比分行：数字用 24px；球员数据行：第一列队名 19% + 数据列 81%
        cls = "rb-score" if "font-size:24px" in chunk else (
            "rb-roster" if "width:81%" in chunk else "")
        if not cls:
            continue
        tag_end = s.find(">", m.end())
        if tag_end == -1 or "class=" in s[m.start():tag_end]:
            continue
        marks.append((tag_end, f' class="{cls}"'))
    for pos, add in reversed(marks):
        s = s[:pos] + add + s[pos:]
    return s


def body_of(doc: str) -> str:
    """取 HTML 的 body 内容，剥掉 script/style；不改稿件本身的内联排版。"""
    m = re.search(r"<body[^>]*>(.*?)</body>", doc, re.S | re.I)
    s = m.group(1) if m else doc
    s = re.sub(r"<\s*script\b[^>]*>.*?<\s*/\s*script\s*>", "", s, flags=re.S | re.I)
    s = re.sub(r"<\s*style\b[^>]*>.*?<\s*/\s*style\s*>", "", s, flags=re.S | re.I)
    # 战报正文里的走势图是相对 docs/ 的路径，站点上要退回上一级
    s = re.sub(r"(\bsrc=[\"'])charts/", r"\1../charts/", s)
    s = tag_tables_for_mobile(s)
    return s.strip()


def drop_dup_title(body: str, title: str) -> str:
    """删掉正文开头那个和页面标题一模一样的大标题。

    英语稿的第一行就是标题（页面 head 已经有一遍），正文里再来一遍
    等于同一句话在一屏里说两次；只在这一处修显示，稿件本身不动。
    """
    m = re.search(r'<div style="font-size:25px;font-weight:bold;[^"]*">(.*?)</div>',
                  body, re.S)
    if not m:
        return body
    text = htmlmod.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
    if text and text == str(title).strip():
        return body[:m.start()] + body[m.end():]
    return body


def first_line_md(md: str) -> str:
    for line in md.splitlines():
        if line.strip().startswith("# "):
            return line.strip()[2:].strip()
    return ""


def beijing_date(us_date: str) -> str:
    """美国比赛日 → 北京时间日期（次日）。

    稿件里存的 date 都是美国当地比赛日（ESPN scoreboard 口径）；NBA/NCAA 比赛
    大多在美国当地晚间开打，落到北京已经是次日。首页统一显示北京时间，避免
    读者把「11-30 战报」误当成 11-30 就能看到。
    """
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(us_date or ""))
    if not m:
        return str(us_date or "")
    try:
        d = datetime.strptime(m.group(0), "%Y-%m-%d") + timedelta(days=1)
        return d.strftime("%Y-%m-%d")
    except ValueError:
        return str(us_date or "")


# 各栏目每天的常规出稿时刻（北京时间）。首页「最近更新」要按真实出稿先后排，
# 但样本里只有日期、没有秒级时间戳，所以用这组固定时刻当同日内的先后依据。
# 改动窗口时记得同步这里：文摘 07:30（含 08:30/09:40 兜底）、战报首档 14:07、
# 英语 15:40、留洋周三 18:00 / 周六 14:00。
PUBLISHED_HHMM = {"digest": (7, 30), "report": (14, 10),
                  "english": (15, 45), "ncaa": (18, 0)}


def published_at(a: dict) -> str:
    """首页「最近更新」的排序键：折算成「北京日期 + 当天出稿时刻」。

    不能只按 a["date"] 排——四个栏目的 date 口径不同：战报/英语存的是美国比赛日
    （落到北京要 +1 天），文摘存的是北京出稿日，留洋存的是比赛周区间。混在一起排，
    早上 07:30 出的文摘就会压住下午 14 点才出的战报，看起来像「刚发的排到了后面」。

    12-05 用户定的第二条：**有真实出稿时间（at）就用真实的**。补跑的稿子（晚上
    21:40 才补出英语 010）必须排在最前，不能还按 15:45 的档期排在 18:00 的留洋
    后面。at 只有新稿才有（english/digest 的 generated_at、战报的 updated），
    老稿和历史页照旧回落档期，顺序不会乱跳。
    """
    at = str(a.get("at") or "").strip()
    if re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d$", at):
        return at
    kind = a.get("kind") or ""
    d = str(a.get("date") or "")
    if kind == "ncaa":
        m = re.search(r"(\d{4}-\d{2}-\d{2})\s*[—–-]\s*(\d{4}-\d{2}-\d{2})",
                      str(a.get("date_label") or ""))
        if m:
            d = m.group(2)
    if kind in ("report", "english") and not (a.get("offseason") or a.get("placeholder")):
        # 这两个栏目的 date 是美国比赛日，落到北京要 +1 天。
        # 休赛期例外：那时没有比赛日，稿子里的 date 就是北京今天（讲的是
        # 联盟新闻），再 +1 会整期跳到明天。词库占位期同理（12-11 加：
        # 空场日补位的那期 date 存的是北京今天，不是比赛日）。
        # 留洋不换算：它是「比赛周区间」，区间右端已经是能看到的最后一晚，
        # 再 +1 天会把周报的排序位整体推到第二天（12-10 用户发现
        # 「留洋没排在最前」的另一半原因就在这里）。
        d = beijing_date(d)
    hh, mm = PUBLISHED_HHMM.get(kind, (23, 59))
    return f"{d} {hh:02d}:{mm:02d}"


def shown_date(a: dict) -> str:
    """列表/卡片上露出来的那个「稿件日期」，全站同一个口径。

    2027-01-01 用户指出首页不统一：卡片上的每日篮球英语写 2026-12-31，
    正下方「最近更新」同一篇写 2027-01-01。原因是卡片/栏目页走 list_label
    （英语=北京比赛日，12-30 那场球算 12-31），而最近更新走 published_at
    （真实出稿时刻，这期 1-1 09:37 才出）。英语早档出稿日期永远比比赛日
    晚一天，两处就一直差一天。

    现在统一成 list_label 的主日期：
      · 战报 → 北京比赛日；文摘 → 北京出稿日；英语 → 北京比赛日（休赛期/词库期是北京当日）
      · 留洋例外：list_label 是比赛周区间（11-23 — 11-29），取区间右端
        —— 否则最新一期留洋顶在最前却写着 11-23，看着比下面的 12-05 还旧。
    排序仍用 published_at（真实出稿时刻），这里只管显示。
    """
    if a.get("kind") == "ncaa":
        return published_at(a)[:10]
    return list_label(a)[0] or published_at(a)[:10]


def beijing_label(label: str, us_date: str) -> str:
    """把「美国比赛日」的日期标签换成北京时间。

    全站只用北京时间，标不标时区都是北京时间，所以不再追加「（北京时间）」
    —— 四个栏目各写各的，读者看到「12 月 4 日」就够了。唯一保留美国时间的
    地方是战报正文页（那里比分和比赛日一一对应，换算反而对不上）。
    """
    s = str(label or "")
    if "—" in s:
        # 区间：2026-11-23 — 2026-11-29 → 两端各 +1 天
        s = re.sub(r"(\d{4})-(\d{2})-(\d{2})",
                   lambda m: beijing_date(m.group(0)), s)
    else:
        m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", s)
        if m:
            y, mo, dy = m.groups()
            cn = beijing_date(f"{y}-{int(mo):02d}-{int(dy):02d}")
            cn_m = re.match(r"(\d{4})-(\d{2})-(\d{2})", cn)
            if cn_m:
                y2, mo2, dy2 = cn_m.groups()
                s = s[:m.start()] + f"{y2} 年 {int(mo2)} 月 {int(dy2)} 日" + s[m.end():]
        elif re.match(r"^\d{4}-\d{2}-\d{2}", s):
            s = beijing_date(s[:10]) + s[10:]
    # 历史页/旧稿里可能还挂着时区说明，全站都不写这四个字，直接抹掉
    s = re.sub(r"（(?:北京时间|美国时间)）", "", s)
    return s.strip()


def list_label(a: dict) -> tuple[str, str]:
    """列表页左侧的日期：全站统一北京时间、统一 YYYY-MM-DD（副行只放补充说明）。

    之前四个栏目各写各的——战报「2026-12-03（美国时间）」、英语「2026 年 12 月
    3 日比赛日」、留洋「2026-11-23 — 11-29」，一行里三种写法，看着很乱。
    日期列只有 132px，中文全写会断行，所以主行一律用数字日期。
    """
    kind = a.get("kind")
    if kind == "digest":
        # 文摘的 date 本来就是北京出稿日，不再 +1
        return str(a.get("date") or ""), ""
    if kind == "ncaa":
        lab = str(a.get("date_label") or "")
        m = re.match(r"(\d{4}-\d{2}-\d{2})\s*[—–-]\s*(\d{4}-\d{2}-\d{2})", lab)
        if m:
            # 比赛周本身是美国当地周一—周日，换算成北京时间会跨成周二—周一，
            # 和正文里「11 月 23 日 · 周一」对不上，所以区间原样保留，只去时区字样
            return m.group(1), f"— {m.group(2)[5:]}"
        return lab, ""
    if kind == "english":
        # 「比赛日」三个字去掉：四个栏目日期栏只放日期，看着才齐（12-04 用户要求）
        if a.get("offseason") or a.get("placeholder"):
            # 休赛期 / 词库占位期存的是北京日期，不换算
            return str(a.get("date") or ""), ""
        return beijing_date(a.get("date") or ""), ""
    # 战报：列表按北京时间（正文页仍写美国时间）
    return beijing_date(a.get("date") or ""), ""


def ld_website(base: str) -> str:
    host = base.rstrip("/")
    return json.dumps({
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "一球不落",
        "alternateName": ["Every Ball Counts", "球不落"],
        "url": host + "/",
        "inLanguage": "zh-CN",
        "description": "每天一份 NBA 数据战报、每日篮球英语、中国球员留洋追踪。",
    }, ensure_ascii=False)


def ld_article(a: dict, base: str) -> str:
    host = base.rstrip("/")
    link = f"{host}/{a['path']}"
    return json.dumps({
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": a["title"],
        "description": a.get("desc") or a["title"],
        "datePublished": a.get("date") or "",
        "dateModified": a.get("updated") or a.get("date") or "",
        "inLanguage": "zh-CN",
        "url": link,
        "mainEntityOfPage": {"@type": "WebPage", "@id": link},
        "image": host + "/assets/avatar.png",
        "author": {"@type": "Person", "name": "Zyz"},
        "publisher": {"@type": "Organization", "name": "一球不落",
                      "logo": {"@type": "ImageObject", "url": host + "/assets/avatar.png"}},
    }, ensure_ascii=False)


def page(title: str, active: str, content: str, prefix: str = "",
         description: str = "", back_home: bool = True,
         url: str = "", ld: str = "", og_type: str = "website",
         script: str = "") -> str:
    """统一外壳：品牌头 + 导航 + 内容 + 页脚。

    back_home=False 时不在页脚上方输出底部按钮——正文页会自己把按钮
    放在正文正下方（在「更早一期」那行之前），免得被当成页脚的一部分。
    """
    nav = nav_html(active, prefix)
    # 底部「回到首页」12-05 全站撤掉：顶栏五项 + 面包屑已经足够回去，底部再来一次是重复。
    # back_home 参数留着只为兼容调用方，不再输出任何东西。
    # 搜索引擎用：canonical 与 og:url 一律指线上绝对地址，
    # 本地 site/ 与 docs/ 生成同一份，不会因为相对路径被当成两个页面。
    site = SITE_BASE.rstrip("/")
    canon = f"{site}/{url}" if url else site + "/"
    ld_html = (f'<script type="application/ld+json">{ld}</script>' if ld else "")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · Zyz</title>
<meta name="description" content="{esc(description or title)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<link rel="canonical" href="{canon}">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="一球不落 Every Ball Counts">
<meta property="og:title" content="{esc(title)} · Zyz">
<meta property="og:description" content="{esc(description or title)}">
<meta property="og:url" content="{canon}">
<meta property="og:image" content="{site}/assets/avatar.png">
<meta property="og:locale" content="zh_CN">
<meta name="twitter:card" content="summary">
<meta name="theme-color" content="#faf7f2">
<link rel="alternate" type="application/rss+xml" title="一球不落" href="{site}/feed.xml">
<link rel="icon" type="image/png" href="{prefix}assets/favicon.png?v={ICON_VER}">
<link rel="alternate icon" href="{prefix}favicon.ico">
<link rel="apple-touch-icon" href="{prefix}assets/apple-touch-icon.png">
<link rel="stylesheet" href="{prefix}assets/style.css?v={CSS_VER}">
{analytics_snippet(prefix)}
{ld_html}
</head>
<body>
<a class="skip" href="#main">跳到正文</a>
<header class="site-head"><div class="wrap">
  <a class="brand-mark" href="{prefix}index.html" aria-label="一球不落首页">
    <img class="logo" src="{prefix}assets/wordmark.png?v={LOGO_VER}" alt="球不落">
    <span><b>一球不落</b><small>EVERY BALL COUNTS</small></span>
  </a>
  <nav class="site-nav" aria-label="主导航">{nav}</nav>
</div></header>
{content}
<footer class="site-foot"><div class="wrap">
  <span><b>球不落</b> ｜ 每天一份 NBA 战报，只写场上发生的事 <span class="foot-rss">｜ <a href="{prefix}subscribe.html">RSS 订阅</a></span></span>
  <span>基于公开赛事资料撰写，与 NBA、NCAA 及任何转播平台无关联。</span>
{FOOT_BOTTOM}
</div></footer>
{script}
</body>
</html>
"""


def article(kind: str, slug: str, title: str, date: str, date_label: str,
            desc: str, body: str, charts: set[str] | None = None,
            updated: str = "", existing: bool = False, games: int = 0,
            at: str = "") -> dict:
    """at = 真实出稿时刻（北京 "YYYY-MM-DD HH:MM"）。

    12-05 用户定的：首页「最近更新」按**真实出稿时间**排，不再按栏目的名义档期。
    补跑的稿子（比如晚上 21:40 才补出来的英语）应该跳到最前，而不是按 15:45
    的档期排在 18:00 的留洋后面。at 为空（老稿、历史页、留洋）时回落档期。
    """
    return {"kind": kind, "slug": slug, "title": title, "date": date,
            "date_label": date_label, "desc": desc, "body": body,
            "charts": charts or set(), "updated": updated,
            "existing": existing, "games": games, "at": at,
            "path": f"{kind}/{slug}.html", "url": f"{kind}/{slug}.html"}


def at_of(d: dict) -> str:
    """把 JSON 里的 generated_at（带 +08:00 的 ISO 串）折成 "YYYY-MM-DD HH:MM"。"""
    gen = str((d or {}).get("generated_at") or "")
    if not gen:
        return ""
    try:
        from datetime import datetime as _dt
        return _dt.fromisoformat(gen).strftime("%Y-%m-%d %H:%M")
    except Exception:
        m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)", gen)
        return f"{m.group(1)} {m.group(2)}" if m else ""


def report_games(s: str) -> int:
    """战报页里当期的总场次：题头那行「共 8 场 ｜ 每行格式…」。

    注意别拿「全联盟 N 场，上述是值得关注场次」——那是明天的场次，
    也不是「今天 N 场」这种正文里会变的说法；只认题头这一处。
    """
    t = re.sub(r"<[^>]+>", "", s)
    m = re.search(r"共\s*(\d+)\s*场\s*[｜|]", t) or re.search(r"今天\s*(\d+)\s*场", t)
    return int(m.group(1)) if m else 0


def list_desc(a: dict) -> str:
    """列表行的摘要：标题已经写了「共 N 场」，摘要开头就别再重复「今天 N 场，」。"""
    d = str(a.get("desc") or "")
    if int(a.get("games") or 0):
        d = re.sub(r"^今天\s*\d+\s*场[，,]\s*", "", d)
    return d


def list_title(a: dict) -> str:
    """列表行的标题：战报后面挂「（共 N 场）」。"""
    n = int(a.get("games") or 0)
    tail = f'<span class="cnt">（共 {n} 场）</span>' if n else ""
    return esc(a["title"]) + tail


def home_title(a: dict) -> str:
    """首页卡片 / 最近更新里的标题。

    留洋的标题自带「· 2026 年 11 月 23 日 — 11 月 29 日」，左边日期栏已经写了
    区间，再重复一遍会把卡片撑到四行，所以首页只留「中国球员留洋周报」。
    """
    t = str(a.get("title") or "")
    if a.get("kind") == "ncaa":
        return re.sub(r"\s*·\s*\d{4}\s*年.*$", "", t).strip() or t
    return t


def home_list_title(a: dict) -> str:
    if a.get("kind") == "ncaa":
        return esc(home_title(a))
    return list_title(a)


def scan_report_history() -> list[dict]:
    """扫描 docs/report/ 里已生成的战报页，作为历史归档。

    战报每期一个按日期命名的文件（report/2026-11-30.html），生成器只覆盖
    当天那份、从不删旧文件。所以历史页一直都在，这里把它们读回来列进归档，
    避免网站看起来「只有一篇」。
    """
    out: list[dict] = []
    rep_dir = DOCS / "report"
    if not rep_dir.exists():
        return out
    for p in rep_dir.glob("*.html"):
        m = re.match(r"(\d{4}-\d{2}-\d{2})$", p.stem)
        if not m:
            continue
        try:
            s = p.read_text(encoding="utf-8")
        except Exception:
            continue
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", s, re.S)
        title = re.sub(r"<[^>]+>", "", h1.group(1)).strip() if h1 else f"{m.group(1)} NBA 数据战报"
        meta = re.search(r'<p class="meta"><i>(.*?)</i>', s, re.S)
        label = re.sub(r"<[^>]+>", "", meta.group(1)).strip() if meta else f"{m.group(1)}（美国时间）"
        dm = re.search(r'<meta name="description" content="([^"]*)"', s, re.S)
        desc = htmlmod.unescape(dm.group(1)).strip() if dm else ""
        out.append(article("report", m.group(1), htmlmod.unescape(title), m.group(1),
                           htmlmod.unescape(label), desc, "", existing=True,
                           games=report_games(s)))
    return out


def scan_remote_reports() -> list[dict]:
    """在线兜底：把线上已发布的战报页也读进归档。

    云端 workflow 只往 GitHub 推，不会回写到本机 docs/。本机一旦落后，
    只扫本地文件就会把刚出的那期漏掉——归档和首页「少一期」就是这么来的。
    """
    out: list[dict] = []
    for page in ("report/", "report/p2.html", "report/p3.html", "report/p4.html"):
        doc = fetch_text(page, False)
        if not doc:
            continue
        # 日期可能带一行小字（<i>（美国时间）</i>），也可能还是早期的一串纯文本
        for m in re.finditer(
                r'<a href="(\d{4}-\d{2}-\d{2})\.html">\s*'
                r'<span class="date">([^<]*)(?:<i>([^<]*)</i>)?</span>\s*'
                r'<span class="ttl">(.*?)</span><span class="arrow"', doc, re.S):
            slug, label, ttl = m.group(1), (m.group(2) + (m.group(3) or "")), m.group(4)
            sub = re.search(r'<span class="sub">(.*?)</span>', ttl, re.S)
            desc = htmlmod.unescape(re.sub(r"<[^>]+>", "", sub.group(1))).strip() if sub else ""
            title = re.sub(r"<[^>]+>", "",
                           re.sub(r'<span class="sub">.*?</span>', "", ttl, flags=re.S)).strip()
            page_doc = fetch_text(f"report/{slug}.html", False) or ""
            out.append(article("report", slug, htmlmod.unescape(title), slug,
                               htmlmod.unescape(label), desc, "", existing=True,
                               games=report_games(page_doc)))
    return out


def collect_report(offline: bool) -> list[dict]:
    """最新一期 + 本地 / 线上全部历史页，按日期倒序。"""
    history = scan_report_history()
    if not offline:
        known = {a["date"] for a in history}
        remote = [a for a in scan_remote_reports() if a["date"] not in known]
        if remote:
            print(f"  · 线上另有 {len(remote)} 期本地没有的战报，已补进归档")
            history.extend(remote)
    data = fetch_text("latest.json", offline)
    doc = fetch_text("report.html", offline)
    if not data or not doc:
        print("  ! 战报未取到（latest.json / report.html 都不在），只用历史页")
        history.sort(key=lambda a: a["date"], reverse=True)
        return history[:REPORT_KEEP]
    try:
        d = json.loads(data)
    except Exception:
        print("  ! latest.json 解析失败，只用历史页")
        history.sort(key=lambda a: a["date"], reverse=True)
        return history[:REPORT_KEEP]
    date = str(d.get("game_date") or "")
    title = d.get("headline") or (f"{date} NBA 数据战报" if date else "NBA 数据战报")
    desc = d.get("lead") or ""
    # 本文更新北京时间（精确到分钟）：latest.json 的 generated_at 是带 +08:00 的 ISO 串。
    # 只取日期 + 时分，别把秒和时区露出来。
    updated = ""
    gen = str(d.get("generated_at") or "")
    if gen:
        try:
            from datetime import datetime as _dt
            updated = _dt.fromisoformat(gen).strftime("%Y-%m-%d %H:%M")
        except Exception:
            m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)", gen)
            if m:
                updated = f"{m.group(1)} {m.group(2)}"
    # 说明语「在今天的比赛里…」之类不放；战报正文保持网页版原样
    charts = set(re.findall(r"""(?:src|href)=["']charts/([\w.-]+\.png)["']""", doc))
    latest = article("report", date or "latest", title, date, f"{date}（美国时间）",
                     desc, body_of(doc), charts, updated=updated,
                     games=int(d.get("total_games") or 0) or report_games(doc),
                     at=updated)
    # 战报栏目页顶上要放「下一个比赛日重点比赛」，数据直接用当期战报的明日焦点，
    # 措辞在渲染时从「明天」改成「当天」。挂在最新一期上，归档页取得到。
    latest["tomorrow"] = d.get("tomorrow")
    # 同日期以最新一期为准（覆盖历史页里那份的标题/摘要），其余历史页保留
    merged = {a["date"]: a for a in history}
    merged[latest["date"]] = latest
    # 战报只留最近 20 期：更早的比分价值不大，有价值的在另外三个栏目。
    # 注意只影响列表与 RSS，磁盘上/线上旧页不删（公众号旧链接还能打开）。
    return sorted(merged.values(), key=lambda a: a["date"], reverse=True)[:REPORT_KEEP]


def collect_english() -> list[dict]:
    out = []
    files = sorted(SAMPLES.glob("每日英语-*.json"),
                   key=lambda p: int(re.sub(r"\D", "", p.stem.split("-")[-1]) or 0),
                   reverse=True)
    for jf in files:
        no = jf.stem.split("-")[-1]
        hf = SAMPLES / f"每日英语-{no}.html"
        mf = SAMPLES / f"每日英语-{no}.md"
        if not hf.exists() or not mf.exists():
            continue
        try:
            d = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        # 12-10 用户定：词库期只是占位，次日出真新闻期后就不该再占一个
        # 「这一天」（否则 12-09 / 12-08 各出现两期，日期看着重复）。
        # 只从栏目列表里摘掉；正文页和「全部词条索引」都留着 ——
        # 老链接不失效，词条也还在，读者照样翻得到。
        if str(d.get("superseded_by") or "").strip():
            continue
        md = mf.read_text(encoding="utf-8")
        raw_title = first_line_md(md)
        title = re.sub(r"^每日(篮球)?英语\s*\d+\s*·\s*", "", raw_title) or raw_title
        dm = re.search(r"摘要：(.+)", md)
        desc = (dm.group(1).strip() if dm else "")
        date = str(d.get("date") or "")
        body = drop_dup_title(body_of(hf.read_text(encoding="utf-8")), title)
        out.append(article("english", no, title, date,
                           d.get("date_label") or date, desc, body,
                           at=at_of(d)))
        # 休赛期 / 词库占位期的稿子 date 是北京日期（不是美国比赛日），日期换算要跳过
        out[-1]["offseason"] = bool(d.get("offseason"))
        out[-1]["placeholder"] = bool(d.get("placeholder"))
    # 12-10 用户发现「顺序对、时间显示不对」：以前按期号排，碰上「词库期 +
    # 次日补的新闻期」这种同一天两期，左边日期就会上下跳（12-09、12-08、
    # 12-09…）。改成按**显示出来的那个日期**倒序，同一天再按期号倒序 ——
    # 读到的日期一定是从新到旧，不会回头。
    out.sort(key=lambda a: (list_label(a)[0], int(a["slug"])), reverse=True)
    return out


def collect_digest() -> list[dict]:
    """ESPN 文摘。读 samples/ESPN文摘-NNN.json + 同名 md/html（md 给标题和摘要）。"""
    out = []
    files = sorted(SAMPLES.glob("ESPN文摘-*.json"),
                   key=lambda p: int(re.sub(r"\D", "", p.stem.split("-")[-1]) or 0),
                   reverse=True)
    for jf in files:
        no = jf.stem.split("-")[-1]
        hf = SAMPLES / f"ESPN文摘-{no}.html"
        mf = SAMPLES / f"ESPN文摘-{no}.md"
        if not hf.exists() or not mf.exists():
            continue
        try:
            d = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        md = mf.read_text(encoding="utf-8")
        raw_title = first_line_md(md)
        title = re.sub(r"^ESPN\s*文摘\s*\d+\s*·\s*", "", raw_title) or raw_title
        dm = re.search(r"摘要：(.+)", md)
        desc = (dm.group(1).strip() if dm else "")
        date = str(d.get("date") or "")
        body = drop_dup_title(body_of(hf.read_text(encoding="utf-8")), title)
        out.append(article("digest", no, title, date,
                           d.get("date_label") or date, desc, body,
                           at=at_of(d)))
    return out


def plain_md(s: str) -> str:
    """把稿子里的 **强调** 与 `代码` 去掉，只留可读纯文本（词库列表用）。"""
    s = str(s or "")
    s = s.replace("**", "").replace("`", "")
    s = re.sub(r"[ \t\u3000]+", " ", s)
    return s.strip()


def collect_words() -> list[dict]:
    """把每期「每日篮球英语」的词条抽成索引数据。

    只读 JSON（词、释义、标题都在里面），不解析正文，改稿不会让索引错位。
    同一个词 30 天内不重复，所以这张表同时是查重表。
    """
    rows = []
    for jf in sorted(SAMPLES.glob("每日英语-*.json"),
                     key=lambda p: int(re.sub(r"\D", "", p.stem.split("-")[-1]) or 0)):
        try:
            d = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            continue
        word = str(d.get("word") or "").strip()
        no = int(d.get("no") or 0)
        if not word or not no:
            continue
        if not (SAMPLES / f"每日英语-{no:03d}.html").exists():
            continue
        meaning = plain_md(d.get("meaning"))
        # 释义原文常写成「hold off = 顶住…」，词条已经在左边，去掉重复的前缀
        if meaning.lower().startswith(word.lower() + " = "):
            meaning = meaning[len(word) + 3:]
        title = plain_md(d.get("title"))
        first = re.match(r"[a-z]", word.lower())
        rows.append({
            "no": no,
            "slug": f"{no:03d}",
            "date": str(d.get("date") or ""),
            "word": word,
            "meaning": meaning,
            "title": title,
            "letter": first.group(0) if first else "",
            "key": " ".join([word, meaning, title]).lower(),
        })
    rows.sort(key=lambda r: r["no"], reverse=True)
    return rows


def write_words(out: Path, words: list[dict], base: str) -> None:
    """英语栏目的词库索引页 english/words.html。

    页面是给网站读者和搜索引擎看的（不进公众号），所以可以用少量原生 JS：
    输入即筛、按首字母跳。词条只增不减，越攒越值钱。
    """
    c = COL["english"]
    letters = sorted({w["letter"] for w in words if w["letter"]})
    chips = [f'<button type="button" class="on" data-l="" aria-pressed="true">全部 {len(words)}</button>']
    for L in letters:
        n = sum(1 for w in words if w["letter"] == L)
        chips.append(f'<button type="button" data-l="{L}" aria-pressed="false">'
                     f'{L.upper()} <b>{n}</b></button>')
    rows = []
    for w in words:
        # 词条与期号同占左侧一栏（期号在词条下面），释义占右栏。
        # 这样短词不会在中间留出一大片空白，期号也不会孤零零飘在行尾。
        rows.append(
            f'<li data-l="{w["letter"]}" data-k="{esc(w["key"])}">'
            f'<a href="{w["slug"]}.html">'
            f'<span class="w">{esc(w["word"])}</span>'
            f'<span class="src">第 {w["no"]:03d} 期 · {esc(w["date"])}</span>'
            f'<span class="m">{esc(w["meaning"])}</span>'
            f'</a></li>')
    terms = [{"@type": "DefinedTerm", "name": w["word"],
              "description": w["meaning"],
              "url": f"{base.rstrip('/')}/english/{w['slug']}.html"} for w in words]
    ld = json.dumps({"@context": "https://schema.org", "@type": "DefinedTermSet",
                     "name": "篮球英语词库", "inLanguage": "zh-CN",
                     "url": f"{base.rstrip('/')}/english/words.html",
                     "hasDefinedTerm": terms}, ensure_ascii=False)
    # 占位符里的例子必须出自词库本身：写死过一个 comeback，词库里根本没有这个词，
    # 读者照着搜是空的。这里取最近两期词条（永远搜得到），再说明中英文都能搜。
    if words:
        demo = [w["word"] for w in words[:2]]
        if len(demo) > 1:
            ph = f"试试 {demo[0]} 或 {demo[1]}，中英文都能搜"
        else:
            ph = f"试试 {demo[0]}，中英文都能搜"
    else:
        ph = "搜英文词或中文释义"
    body = f"""<main class="archive wrap words-page" id="main" style="--col-color:{c['color']}">
  <div class="archive-head">
    <p class="archive-kicker">GLOSSARY / ENGLISH</p>
    <h1>篮球英语词库</h1>
    <p>每期「每日篮球英语」从当天赛后稿里捡一个词或搭配，同一个词 30 天内不重复。按期号倒序，点词条回原期。</p>
    <a class="archive-link" href="index.html">← 回到英语栏目</a>
  </div>
  <div class="words-tools" role="search">
    <label class="words-label" for="wq">搜词条</label>
    <input id="wq" class="words-search" type="search" autocomplete="off"
           placeholder="{esc(ph)}">
    <div class="words-letters" id="wl" role="group" aria-label="按首字母筛选">
      {''.join(chips)}
    </div>
  </div>
  <ul class="word-list" id="wlist">{''.join(rows)}</ul>
  <p class="words-empty" id="wempty" hidden>没有匹配的词条，换个写法试试。</p>
  <p class="words-foot" id="wcount" aria-live="polite">共 {len(words)} 条。词条解释都标注了原句出处，英文原句来自当天比赛的公开赛后稿，中文讲解为自写。</p>
</main>
<script>
(function () {{
  var q = document.getElementById('wq'),
      list = document.getElementById('wlist'),
      box = document.getElementById('wl'),
      empty = document.getElementById('wempty'),
      count = document.getElementById('wcount'),
      items = [].slice.call(list.children),
      total = items.length,
      letter = '';
  function apply() {{
    var t = (q.value || '').trim().toLowerCase(), n = 0;
    items.forEach(function (li) {{
      var ok = (!letter || li.getAttribute('data-l') === letter) &&
               (!t || (li.getAttribute('data-k') || '').indexOf(t) > -1);
      li.hidden = !ok;
      if (ok) n++;
    }});
    empty.hidden = n > 0;
    count.textContent = n === total ? '共 ' + total + ' 条。词条解释都标注了原句出处，英文原句来自当天比赛的公开赛后稿，中文讲解为自写。'
                                    : '筛出 ' + n + ' 条，共 ' + total + ' 条。';
  }}
  q.addEventListener('input', apply);
  box.addEventListener('click', function (e) {{
    var b = e.target.closest('button');
    if (!b) return;
    [].forEach.call(box.children, function (x) {{
      x.classList.remove('on');
      x.setAttribute('aria-pressed', 'false');
    }});
    b.classList.add('on');
    b.setAttribute('aria-pressed', 'true');
    letter = b.getAttribute('data-l') || '';
    apply();
  }});
}})();
</script>"""
    (out / "english" / "words.html").write_text(
        page("篮球英语词库", "english", body, "../",
             f"每期「每日篮球英语」捡来的词与搭配，共 {len(words)} 条，可搜索、按首字母筛，点词条回原期。",
             url="english/words.html", ld=ld), encoding="utf-8")


def write_subscribe(out: Path, base: str) -> None:
    """订阅说明页 subscribe.html。

    没有公众号推送、也没有邮件列表，RSS 是唯一的「订阅」；但把地址和阅读器
    说明塞在首页卡片里既挤又难看，所以单独一页，首页只留页脚入口。
    """
    host = base.rstrip("/") if base and "example.com" not in base else "https://nba.20120122.xyz"
    feed = f"{host}/feed.xml"
    body = f"""<main class="archive wrap sub-page" id="main" style="--col-color:var(--brand-ink)">
  <div class="archive-head">
    <p class="archive-kicker">SUBSCRIBE / RSS</p>
    <h1>订阅这个站</h1>
    <p>这里没有公众号推送，也没有邮件列表。想看新稿，用 RSS：一个地址，任何阅读器都能读，不用注册、不收邮箱。</p>
  </div>

  <section class="sub-sec">
    <h2>复制订阅地址</h2>
    <div class="feed-box">
      <code id="feedurl">{esc(feed)}</code>
      <button type="button" class="copy" data-copy="{esc(feed)}">复制地址</button>
    </div>
    <p class="feed-alt">想在浏览器里看看它长什么样，直接打开 <a href="feed.xml">feed.xml</a>。</p>
    <p class="sub-hint" id="copied" aria-live="polite"></p>
  </section>

  <section class="sub-sec">
    <h2>装一个阅读器</h2>
    <p>RSS 阅读器就是一个「只放你想看的站」的收件箱。下面几个都有免费版，装一个即可：</p>
    <ul class="reader-list">
      <li><b>Feedly</b><span>网页、iOS、Android。注册账号后直接在网页里添加订阅源，最省事。</span></li>
      <li><b>Inoreader</b><span>网页、iOS、Android。界面偏信息密度高，适合订很多源。</span></li>
      <li><b>NetNewsWire</b><span>macOS、iOS。开源免费，不注册账号也能用。</span></li>
      <li><b>ReadYou</b><span>Android 开源客户端；Windows 上可用 Fluent Reader。</span></li>
      <li><b>不装也行</b><span>把首页加入浏览器书签或微信收藏，代价是不会有任何提醒。</span></li>
    </ul>
  </section>

  <section class="sub-sec">
    <h2>在阅读器里添加</h2>
    <p>找到「添加订阅源 / Add feed / Add subscription」，把上面复制的地址粘进去。多数阅读器也认域名，直接输 <code>nba.20120122.xyz</code> 会自动找到 <code>/feed.xml</code>。</p>
  </section>

  <section class="sub-sec">
    <h2>会收到什么</h2>
    <p>三个栏目混在一个源里，按时间排：NBA 数据战报（比赛日每天一篇）、每日篮球英语（每两三天一篇）、中国球员留洋追踪（每周三、周六各一篇）。源里保留最近 20 条，更早的去<a href="report/">战报归档</a>、<a href="english/">英语归档</a>、<a href="ncaa/">留洋归档</a>翻。</p>
  </section>

  <section class="sub-sec">
    <h2>不会有什么</h2>
    <p>不收邮箱，没有用户系统，页面没有统计脚本和广告，也没有弹窗。RSS 是一份公开的 XML，谁都能读，包括搜索引擎。</p>
  </section>
</main>
<script>
(function () {{
  var btn = document.querySelector('.copy'),
      tip = document.getElementById('copied');
  if (!btn) return;
  btn.addEventListener('click', function () {{
    var text = btn.getAttribute('data-copy');
    function ok() {{ tip.textContent = '已复制，去阅读器里粘贴即可。'; }}
    function fail() {{ tip.textContent = '自动复制被浏览器拦了，手动选中上面的地址复制。'; }}
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(text).then(ok, fail);
    }} else {{
      var r = document.createRange();
      r.selectNode(document.getElementById('feedurl'));
      var s = window.getSelection();
      s.removeAllRanges();
      s.addRange(r);
      try {{ document.execCommand('copy'); ok(); }} catch (e) {{ fail(); }}
    }}
  }});
}})();
</script>"""
    (out / "subscribe.html").write_text(
        page("订阅这个站", "subscribe", body, "",
             "用 RSS 订阅一球不落：一个地址，任何阅读器都能读；不注册、不收邮箱、没有广告。",
             url="subscribe.html"), encoding="utf-8")


def ncaa_range(hf: Path):
    """从归档文件名或稿件标题取区间，返回 (start, end, slug)。"""
    m = re.search(r"(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})", hf.name)
    if m:
        return m.group(1), m.group(2), f"{m.group(1)}_{m.group(2)}"
    md = hf.with_suffix(".md")
    if md.exists():
        t = first_line_md(md.read_text(encoding="utf-8"))
        m2 = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*[—–-]\s*"
                       r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", t)
        if m2:
            y, m1, d1, m2m, d2 = m2.groups()
            start = f"{y}-{int(m1):02d}-{int(d1):02d}"
            end = f"{y}-{int(m2m):02d}-{int(d2):02d}"
            return start, end, f"{start}_{end}"
    return hf.stem[-10:], hf.stem[-10:], hf.stem


def collect_ncaa() -> list[dict]:
    # 真实出稿时刻的台账（ncaa_auto 写）：首页「最近更新」要按真实时间倒序，
    # 稿件本身只有比赛周区间，没有出稿时间。
    try:
        at_map = json.loads((ARCHIVE / "ncaa-at.json").read_text(encoding="utf-8"))
    except Exception:
        at_map = {}
    files = []
    main = SAMPLES / "中国球员留洋-样例.html"
    if main.exists():
        files.append(main)
    if ARCHIVE.exists():
        files += [p for p in ARCHIVE.glob("中国球员留洋-*.html")
                  if "上一版" not in p.name]
    seen, out = set(), []
    for hf in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True):
        start, end, slug = ncaa_range(hf)
        if slug in seen:
            continue
        seen.add(slug)
        md = hf.with_suffix(".md")
        md_text = md.read_text(encoding="utf-8") if md.exists() else ""
        title = first_line_md(md_text) or "中国球员留洋周报"
        # 「周报」两个字时有时无：11-23 那期是手改的标题，脚本生成的是不带
        # 周报的。统一成「中国球员留洋周报 · …」，列表、标题、正文保持一致。
        title = re.sub(r"^中国球员留洋(?:周报)?", "中国球员留洋周报", title)
        # 标题里的年份用全角中文，列表里 shortened，正文页仍用原标题
        dm = re.search(r"\*\*中国球员合计\s*(.+?)\*\*", md_text)
        desc = dm.group(1).strip() if dm else ""
        out.append(article("ncaa", slug, title, end, f"{start} — {end}",
                           desc, body_of(hf.read_text(encoding="utf-8")),
                           at=str(at_map.get(slug) or "")))
    out.sort(key=lambda a: a["date"], reverse=True)
    return out


PAGE_SIZE = 20     # 归档每页条数，超过就自动分页（p2.html、p3.html…）
# 各栏目每页条数：战报只留最近 20 期，正好一页放完；另三个栏目要长期留着，
# 10 期一页更好翻（12-04：之前全站都是 20，英语到 9 期还看不出分页）。
PAGE_SIZE_BY_KIND = {"report": 20, "english": 10, "digest": 10, "ncaa": 10}
REPORT_KEEP = 20   # 战报只保留最近 20 期，更早的不再进归档列表

# 正文朗读从哪一期开始（2026-12-05 用户定：先只给最近两期，历史不补）。
# 用「期号下限」而不是「最近两期」：按后者判断的话，每出一期新稿，上一期的
# 按钮就会跟着消失，读者刚用过的功能莫名没了。
READ_FROM = {"english": "008", "digest": "001"}


def page_size(kind: str) -> int:
    return PAGE_SIZE_BY_KIND.get(kind, PAGE_SIZE)



def retitle(p: Path, url: str = "", a: dict | None = None) -> None:
    """历史页只做外壳级小补丁：<title> 署名后缀、页脚邮箱、SEO 头部。

    正文一个字不动——历史页正文没载入内存，重写会变空页。
    canonical / og / 结构化数据只往 <head> 里补，已经有了就不重复写。
    """
    try:
        s = p.read_text(encoding="utf-8")
    except Exception:
        return
    new = s
    for old in ("By Rizzot</title>", "* Zyz</title>"):
        new = new.replace(old, "· Zyz</title>")
    # 品牌英文 12-02 已从拼音换成 EVERY BALL COUNTS，但历史页是「只复制不重写」，
    # 11-30 / 12-01 那两期头部还挂着 YI QIU BU LUO，在这里补一刀（幂等）。
    for old in ("YI QIU BU LUO", "Yi Qiu Bu Luo", "yi qiu bu luo"):
        new = new.replace(old, "EVERY BALL COUNTS")
    # 页脚联系方式已全站移除，旧页里那一段整行删掉
    new = re.sub(r'[ \t]*<span>联系方式：<a href="mailto:[^"]+">[^<]*</a></span>\s*\n', "", new)
    # 外壳统一（正文一个字不动）：导航四项/五项不一致、页脚缺订阅入口、样式表
    # 缓存不刷新，都是外壳层的事，历史页也在这里补齐。全部幂等，重复跑不叠加。
    prefix = "" if re.search(r'class="brand-mark" href="index\.html"', new) else "../"
    mnav = re.search(r'<nav class="site-nav"[^>]*>(.*?)</nav>', new, re.S)
    if mnav:
        active = ""
        mon = re.search(r'<a href="([^"]*)"[^>]*class="on"', mnav.group(1))
        if mon:
            active = re.sub(r"^" + re.escape(prefix), "", mon.group(1)).rstrip("/")
        new = (new[:mnav.start()]
               + f'<nav class="site-nav" aria-label="主导航">{nav_html(active, prefix)}</nav>'
               + new[mnav.end():])
    if 'class="skip"' not in new:
        new = new.replace("<body>", '<body>\n<a class="skip" href="#main">跳到正文</a>', 1)
    if re.search(r"<main(?![^>]*\bid=)", new):
        new = re.sub(r"<main(?![\w-])", '<main id="main"', new, count=1)
    new = re.sub(r'assets/style\.css(?:\?v=[0-9a-f]+)?"',
                 f'assets/style.css?v={CSS_VER}"', new)
    # 订阅入口：老页面上是 feed.xml，新口径统一指到说明页
    new = re.sub(rf'href="{re.escape(prefix)}feed\.xml">RSS 订阅',
                 f'href="{prefix}subscribe.html">RSS 订阅', new)
    if "RSS 订阅" not in new and "只写场上发生的事</span>" in new:
        new = new.replace(
            "只写场上发生的事</span>",
            f'只写场上发生的事 ｜ <a href="{prefix}subscribe.html">RSS 订阅</a></span>', 1)
    # 底部「回到首页」全站撤掉（12-05 用户要求）：顶栏 + 面包屑已经能回去，底部再挂
    # 一次是重复。旧正文页是单独一行 <div class="article-foot-nav">，整块删；新一点的
    # 页面是 .article-foot 里的一个链接，只删链接，别把上下期导航一起带走。
    new = re.sub(r'[ \t]*<div class="article-foot-nav">\s*<a class="back-home-link".*?</div>\s*\n',
                 "", new, flags=re.S)
    new = re.sub(r'<a class="back-home-link".*?</a>', "", new, flags=re.S)
    new = re.sub(r'[ \t]*<div class="wrap back-home"[^>]*>\s*<a [^>]*>.*?</a>\s*</div>\s*\n',
                 "", new, flags=re.S)
    new = re.sub(r'assets/wordmark\.png(?!\?v=)', f'assets/wordmark.png?v={LOGO_VER}', new)
    # 页脚统一交给 normalize_footer()（扫全输出目录，含不进 groups 的旧档页）
    # 历史页的 favicon 也补上指纹（12-05 图标改圆），顺手补 favicon.ico 备用引用
    new = re.sub(r'assets/favicon\.png(?!\?v=)', f'assets/favicon.png?v={ICON_VER}', new)
    if 'rel="alternate icon"' not in new:
        new = re.sub(r'(<link rel="icon"[^>]*>)',
                     r'\1\n<link rel="alternate icon" href="' + prefix + 'favicon.ico">',
                     new, count=1)
    # 顶栏保留「球不落（字标图）+ 一球不落（文字）+ 英文副标」三层，
    # 12-05 中途剥掉过一次，这里把历史页缺的补回来（幂等，只动 brand-mark 段）。
    mb = re.search(r'<a class="brand-mark".*?</a>', new, re.S)
    if mb and "一球不落" not in mb.group(0):
        fixed = mb.group(0).replace("<span><small>", "<span><b>一球不落</b><small>", 1)
        new = new[:mb.start()] + fixed + new[mb.end():]
    # 历史页同样要能被搜索引擎读懂：补 canonical / og / Article 结构化数据
    if url and 'rel="canonical"' not in new and "</head>" in new:
        host = SITE_BASE.rstrip("/")
        link = f"{host}/{url}"
        m = re.search(r"<title>(.*?)</title>", new, re.S)
        head = (f'<link rel="canonical" href="{link}">\n'
                f'<meta property="og:type" content="article">\n'
                f'<meta property="og:site_name" content="一球不落 Every Ball Counts">\n'
                f'<meta property="og:title" content="{esc(m.group(1) if m else "")}">\n'
                f'<meta property="og:url" content="{link}">\n'
                f'<meta property="og:image" content="{host}/assets/avatar.png">\n')
        if a:
            head += f'<script type="application/ld+json">{ld_article(a, host)}</script>\n'
        new = new.replace("</head>", head + "</head>", 1)
    if new != s:
        p.write_text(new, encoding="utf-8")


def pager_html(page_no: int, total: int, url: "callable | None" = None) -> str:
    """分页条。默认第 1 页 index.html、第 k 页 pk.html（栏目归档用）。

    首页「最近更新」没有自己的目录（第 1 页就是根目录的 index.html），
    所以传一个 url(k) 回来，生成 recent-pk.html 这种根目录下的页码。
    """
    if total <= 1:
        return ""

    if url is None:
        def url(k: int) -> str:
            return "index.html" if k == 1 else f"p{k}.html"

    parts = []
    if page_no > 1:
        parts.append(f'<a class="step" href="{url(page_no - 1)}">← 上一页</a>')
    else:
        parts.append('<span class="step disabled">← 上一页</span>')
    for k in range(1, total + 1):
        if k == page_no:
            parts.append(f'<span class="num on">{k}</span>')
        else:
            parts.append(f'<a class="num" href="{url(k)}">{k}</a>')
    if page_no < total:
        parts.append(f'<a class="step" href="{url(page_no + 1)}">下一页 →</a>')
    else:
        parts.append('<span class="step disabled">下一页 →</span>')
    return f'<nav class="pager">{"".join(parts)}</nav>'


def tomorrow_block(info: dict | None, sched_ready: bool = False) -> str:
    """战报栏目页顶上的「下一个比赛日重点比赛」。

    内容就是当期战报末尾的「明日焦点」，只是这份列表是给第二天的人看的，
    所以措辞从「明天」改成「当天」。目的：点进战报栏目时，除了翻旧稿，
    还能顺手知道今天有什么球。

    重点场次可能不止一场（全美直播、杯赛淘汰赛），所以这里按 picks 列表渲染；
    「另外这几场」也按实际场次数换词——只有一场时写「另外一场」，
    一场都没有就整块不写（12-04 用户指出：总共两场还写「另外这几场」不合适）。
    """
    if not info:
        return ""
    picks = info.get("picks") or ([info["pick"]] if info.get("pick") else [])
    if not picks:
        return ""
    day = re.sub(r"(\d+)\s*月\s*(\d+)\s*日", r"\1 月 \2 日",
                 str(picks[0].get("bj_date") or "").strip())
    head = f"{day}重点比赛" if day else "重点比赛"

    def one(pick):
        facts = "；".join(str(x) for x in (pick.get("facts") or []))
        time_txt = str(pick.get("bj_time") or "").strip()
        return (
            f'<div class="next-pick">'
            f'<p class="next-main">{esc(str(pick.get("away") or ""))} '
            f'<span class="at">@</span> {esc(str(pick.get("home") or ""))}'
            f'<span class="next-time">{esc(time_txt)}</span></p>'
            + (f'<p class="next-facts">{esc(facts)}</p>' if facts else "")
            + '</div>')

    watch = info.get("watch") or []
    more = ""
    if watch:
        rows = "".join(
            f'<span class="next-pair">{esc(str(w.get("away") or ""))} '
            f'<span class="at">@</span> {esc(str(w.get("home") or ""))}'
            f'<span class="next-time">{esc(str(w.get("bj_time") or ""))}</span></span>'
            for w in watch)
        label = "另外一场" if len(watch) == 1 else "另外这几场"
        more = f'<p class="next-more"><b>{label}</b>{rows}</p>'

    if info.get("status") == "idle":
        foot = "休战那天全联盟没有比赛，上面是下一个比赛日"
    else:
        n = int(info.get("total") or 0)
        listed = len(picks) + len(watch)
        foot = (f"当天全联盟 {n} 场，全在上面了" if n and listed >= n
                else f"当天全联盟 {n} 场，上述是值得关注场次")
    sched = ('<a class="next-sched" href="schedule.html">查看全天赛程 →</a>'
             if sched_ready else "")
    # 12-27：整张卡片都是「查看全天赛程」的点击区（链接用 ::after 铺满卡片），
    # 文字仍只挂在那条链接上，读屏不会把整张卡读成一长串链接名。
    cls = "next-up next-up-link" if sched_ready else "next-up"
    return f"""<section class="{cls}" aria-label="下一比赛日重点比赛">
  <p class="next-kicker">{esc(head)}</p>
  {"".join(one(p) for p in picks)}
  {more}
  <p class="next-foot"><span>{esc(foot)}</span>{sched}</p>
</section>"""


def latest_report_card(a: dict) -> str:
    """战报栏目页第一页：最新一期单独做成通栏大卡片。

    之前最新一期和往期混在同一条列表里，只差日期新旧，一眼看不出哪份是刚出的。
    这里把它抽出来放大：标签、日期与场次数、比分标题、摘要、阅读按钮，
    下面再用「往期战报」小标题把历史列表隔开（12-16 用户定）。
    """
    d_main, _ = list_label(a)
    n = int(a.get("games") or 0)
    meta = " · ".join(x for x in (d_main, f"共 {n} 场" if n else "") if x)
    desc = list_desc(a)
    return (
        f'<a class="latest-report" href="{esc(a["slug"])}.html">'
        '<span class="lr-head">'
        '<span class="lr-badge">最新战报</span>'
        f'<span class="lr-meta">{esc(meta)}</span>'
        '</span>'
        f'<span class="lr-title">{esc(a["title"])}</span>'
        + (f'<span class="lr-desc">{esc(desc)}</span>' if desc else "")
        + '<span class="lr-cta">阅读本期战报 <span aria-hidden="true">→</span></span>'
        '</a>')


def write_archive(out: Path, kind: str, arts: list[dict],
                  standings_ready: bool = False,
                  schedule_ready: bool = False) -> None:
    c = COL[kind]
    extra = {
        "report": f"按比赛日倒序，每期单独存档，只留最近 {REPORT_KEEP} 期。",
        "english": "按比赛日倒序，期号越大越新。",
        "digest": "每天上午更新，只摘原文，不做全文翻译。",
        "ncaa": "每周三、周六更新。",
    }[kind]
    size = page_size(kind)
    total = max(1, (len(arts) + size - 1) // size)
    next_info = next((a.get("tomorrow") for a in arts if a.get("tomorrow")), None)
    for page_no in range(1, total + 1):
        chunk = arts[(page_no - 1) * size: page_no * size]
        # 战报第一页：最新一期走大卡片，其余才进「往期战报」列表（只影响渲染，分页条数不变）
        latest_card = ""
        hist_head = ""
        list_chunk = chunk
        if kind == "report" and page_no == 1 and chunk:
            latest_card = latest_report_card(chunk[0])
            list_chunk = chunk[1:]
            rest = len(arts) - 1
            if rest:
                hist_head = ('<div class="hist-head"><h2>往期战报</h2>'
                             f'<span>共 {rest} 期</span></div>')
        rows = []
        for a in list_chunk:
            d_sub = list_desc(a)
            sub = f'<span class="sub">{esc(d_sub)}</span>' if d_sub else ""
            d_main, d_aside = list_label(a)
            d_html = esc(d_main) + (f"<i>{esc(d_aside)}</i>" if d_aside else "")
            rows.append(
                f'<li><a href="{esc(a["slug"])}.html">'
                f'<span class="date">{d_html}</span>'
                f'<span class="ttl">{list_title(a)}{sub}</span>'
                f'<span class="arrow" aria-hidden="true">→</span></a></li>')
        lead = (tomorrow_block(next_info, sched_ready=schedule_ready)
                if (kind == "report" and page_no == 1) else "")
        # 战报栏目页第一页：列表上方给「东西部排名」留一个入口卡（12-16 用户定：
        # 入口就放战报里边，不改主导航）。
        stand_entry = ""
        if kind == "report" and page_no == 1 and standings_ready:
            stand_entry = (
                '<a class="stand-entry" href="standings.html">'
                '<span class="se-copy">'
                '<span class="se-kicker">NBA 东西部排名</span>'
                '<span class="se-title">前六直通，谁在附加赛区？</span>'
                '<span class="se-desc">东西部最新战绩一览：前 6 名直通季后赛，第 7–10 名打附加赛。</span>'
                '</span>'
                '<span class="se-arrow" aria-hidden="true">查看排名 →</span>'
                '</a>')
        if rows:
            list_html = '<ul class="entry-list">' + "".join(rows) + "</ul>"
        elif latest_card:
            list_html = ""
        else:
            list_html = '<ul class="entry-list"><li class="empty">暂无稿件。</li></ul>'
        body = f"""<main class="archive wrap" id="main" style="--col-color:{c['color']}">
  <div class="archive-head">
    <p class="archive-kicker">COLUMN / {kind.upper()}</p>
    <h1>{esc(c['full'])}</h1>
    <p>{esc(c['desc'])} {esc(extra)}</p>
    {'<a class="archive-link" href="words.html">全部词条索引 →</a>' if kind == 'english' else ''}
  </div>
  {latest_card}
  {stand_entry}
  {lead}
  {hist_head}
  {list_html}
  {pager_html(page_no, total)}
</main>"""
        name = "index.html" if page_no == 1 else f"p{page_no}.html"
        (out / kind / name).write_text(
            page(c["full"], kind, body, "../", c["desc"],
                 url=f"{kind}/" if page_no == 1 else f"{kind}/p{page_no}.html"),
            encoding="utf-8")
    # 篇数变少时清掉多余的分页文件，别留孤页
    for old in (out / kind).glob("p[0-9]*.html"):
        m = re.match(r"p(\d+)$", old.stem)
        if m and int(m.group(1)) > total:
            old.unlink()


def standings_table(conf: dict) -> str:
    """单个分区（东/西）的排名表。前 6 直通；第 7、11 名前面插一条分区隔断行。"""
    rows = []
    for i, t in enumerate(conf.get("teams") or [], 1):
        if i == 7:
            rows.append('<tr class="st-zone playin"><td colspan="6">'
                        '附加赛区 · 第 7–10 名</td></tr>')
        elif i == 11:
            rows.append('<tr class="st-zone out"><td colspan="6">'
                        '无缘季后赛 · 第 11–15 名</td></tr>')
        zone = "po" if i <= 6 else ("playin" if i <= 10 else "out")
        try:
            pct = f"{float(t.get('pct') or 0) * 100:.1f}%"
        except (TypeError, ValueError):
            pct = "—"
        rows.append(
            f'<tr class="zone-{zone}">'
            f'<td class="st-rk">{i}</td>'
            f'<td class="st-tm"><span class="tm-name">{esc(t.get("name"))}</span>'
            f'<span class="tm-abbr">{esc(t.get("abbr"))}</span></td>'
            f'<td class="st-rec">{int(t.get("wins") or 0)}-{int(t.get("losses") or 0)}</td>'
            f'<td class="st-pct">{esc(pct)}</td>'
            f'<td class="st-gb">{esc(t.get("gb") or "—")}</td>'
            f'<td class="st-l10">{esc(t.get("l10") or "—")}</td>'
            f'</tr>')
    return (
        '<section class="stand-card">'
        f'<h2 class="stand-conf">{esc(conf.get("name"))}'
        f'<span>{esc(conf.get("en"))}</span></h2>'
        '<table class="stand-table">'
        '<thead><tr><th class="st-rk">#</th><th class="st-tm">球队</th>'
        '<th class="st-rec">战绩</th><th class="st-pct">胜率</th>'
        '<th class="st-gb">胜差</th><th class="st-l10">近10场</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></section>')


def write_standings(out: Path, d: dict) -> None:
    """东西部排名独立页：/report/standings.html（入口放在战报栏目页）。"""
    season = str(d.get("season") or "")
    fetched = str(d.get("fetched_at") or "")
    source = str(d.get("source") or "ESPN")
    cards = "".join(standings_table(c) for c in (d.get("conferences") or []))
    content = f"""<main class="archive wrap standings-page" id="main" style="--col-color:{COL['report']['color']}">
  <div class="breadcrumb"><a href="../index.html">首页</a> / <a href="./">战报</a> / 东西部排名</div>
  <div class="archive-head">
    <p class="archive-kicker">STANDINGS / {esc(season)}</p>
    <h1>东西部排名</h1>
    <p>{esc(season)} 赛季常规赛排名。前 6 名直通季后赛，第 7–10 名进入附加赛区，第 11–15 名无缘季后赛；每天随战报更新。</p>
  </div>
  <div class="stand-legend" aria-label="分区图例">
    <span class="lg lg-po"><i></i>1–6 直通季后赛</span>
    <span class="lg lg-playin"><i></i>7–10 附加赛区</span>
    <span class="lg lg-out"><i></i>11–15 无缘季后赛</span>
  </div>
  <div class="stand-grid">{cards}</div>
  <p class="stand-note"><b>附加赛怎么打：</b>第 7 对第 8，胜者拿第 7 种子；第 9 对第 10，胜者再和第 7、8 名之间的负者争第 8 种子。<br>数据截至 {esc(fetched)}（北京时间）· 来源 {esc(source)}，最终以 NBA 官方为准。</p>
  <p class="stand-back"><a class="archive-link" href="./">← 回到战报列表</a></p>
</main>"""
    desc = (f"NBA {season} 赛季东西部常规赛排名：前六直通季后赛，"
            f"第 7–10 名进入附加赛区。每天随战报更新。")
    (out / "report" / "standings.html").write_text(
        page(f"东西部排名 · {season} 赛季", "report", content, "../", desc,
             url="report/standings.html"),
        encoding="utf-8")


SCHED_JS = """<script>
(function () {
  var list = document.getElementById('scList');
  if (!list) return;
  var rows = Array.prototype.slice.call(list.querySelectorAll('.sc-game'));
  var nowEl = document.getElementById('scNowTxt');
  var DUR = 150 * 60 * 1000;   /* 一场按 2.5 小时估算，只用来判「进行中」 */
  function bjTime(d) {
    var t = new Date(d.getTime() + 8 * 3600 * 1000), p = function (n) { return ('0' + n).slice(-2); };
    return t.getUTCFullYear() + '-' + p(t.getUTCMonth() + 1) + '-' + p(t.getUTCDate()) +
      ' ' + p(t.getUTCHours()) + ':' + p(t.getUTCMinutes());
  }
  function tick() {
    var now = Date.now(), live = 0;
    rows.forEach(function (li) {
      var s = Number(li.getAttribute('data-start')) || 0;
      var state = now < s ? 'up' : (now < s + DUR ? 'live' : 'done');
      li.classList.toggle('is-live', state === 'live');
      li.classList.toggle('is-done', state === 'done');
      var st = li.querySelector('.sc-status');
      if (!st) return;
      var b = st.querySelector('b');
      var label = state === 'up' ? '未开始' : (state === 'live' ? '进行中' : '已结束');
      if (st.getAttribute('data-state') !== state) st.setAttribute('data-state', state);
      if (b && b.textContent !== label) b.textContent = label;
      /* 初始 HTML 的 hidden 只防无 JS 时误显示；脚本跑起来后一律显示。
         之前 data-state 初值就是 up，全未开始时 attribute 相等 → hidden 永远摘不掉。 */
      st.hidden = false;
      if (state === 'live') live++;
    });
    if (nowEl) {
      nowEl.textContent = '现在 ' + bjTime(new Date()) + (live ? ' · 进行中 ' + live + ' 场' : '');
    }
  }
  tick();
  setInterval(tick, 30000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) tick(); });
})();
</script>"""


def write_schedule(out: Path, sched: dict, info: dict | None = None) -> None:
    """下一比赛日完整赛程：/report/schedule.html（入口 = 战报栏目页「重点比赛」卡片右下角）。

    只列开赛时间（北京时间）与对阵，不显示比分；「进行中」由页内脚本按读者设备的
    当前系统时间估算（开赛起 2.5 小时内），刷新页面或每 30 秒自动重算，不需联网。
    """
    games = [g for g in (sched.get("games") or []) if g.get("bj_time")]
    if not games:
        return
    games.sort(key=lambda g: (g.get("start") or 0, g["bj_time"]))
    bj_date = ""
    if info:
        picks = info.get("picks") or ([info["pick"]] if info.get("pick") else [])
        if picks:
            bj_date = str(picks[0].get("bj_date") or "")
    bj_date = bj_date or str(games[0].get("bj_date") or "")
    day = re.sub(r"(\d+)\s*月\s*(\d+)\s*日", r"\1 月 \2 日", bj_date) or "比赛日"
    day_iso = str(games[0].get("bj_date_iso") or sched.get("date") or "")
    us_date = str(sched.get("date") or "")
    n = len(games)

    rows = []
    for g in games:
        tv = " / ".join(g.get("national") or [])
        rows.append(
            f'<li class="sc-game" data-start="{int(g.get("start") or 0)}">'
            f'<span class="sc-time">{esc(g.get("bj_time"))}</span>'
            f'<span class="sc-match"><span class="sc-away">{esc(g.get("away"))}</span>'
            f'<span class="sc-at">@</span><span class="sc-home">{esc(g.get("home"))}</span>'
            + (f'<span class="sc-tv">{esc(tv)} 全美直播</span>' if tv else "")
            + '</span>'
            '<span class="sc-status" data-state="up" hidden><i></i><b>未开始</b></span>'
            '</li>')

    content = f"""<main class="archive wrap schedule-page" id="main" style="--col-color:{COL['report']['color']}">
  <div class="breadcrumb"><a href="../index.html">首页</a> / <a href="./">战报</a> / 赛程</div>
  <div class="archive-head">
    <p class="archive-kicker">SCHEDULE / {esc(day_iso)}</p>
    <h1>{esc(day)}赛程</h1>
    <p>这一天全联盟 {n} 场的开赛时间（北京时间），按开赛先后排列。只列时间和对阵，不显示比分。</p>
  </div>
  <div class="sc-bar">
    <p class="sc-now"><span class="sc-now-tag">当前北京时间</span><span id="scNowTxt">—</span></p>
    <p class="sc-legend" aria-label="状态图例"><span class="sc-lg"><i></i>未开始</span><span class="sc-lg live"><i></i>进行中</span><span class="sc-lg done"><i></i>已结束</span></p>
  </div>
  <ol class="sc-list" id="scList">
    {"".join(rows)}
  </ol>
  <p class="sc-note"><b>说明：</b>时间均为北京时间。「进行中」按开赛时间估算（一场按 2.5 小时计，不含加时），只用来提示哪场正在打，实际进度以现场为准；比分请看当天战报。<noscript>开启 JavaScript 后，可按当前时间高亮正在进行的比赛。</noscript>{" 比赛日按美国当地时间 " + esc(us_date) + " 计。" if us_date else ""}</p>
  <p class="stand-back"><a class="archive-link" href="./">← 回到战报列表</a></p>
</main>"""
    desc = f"{day} NBA 全部 {n} 场比赛开赛时间（北京时间），按时间排序，并标注未开始 / 进行中 / 已结束。"
    (out / "report" / "schedule.html").write_text(
        page(f"{day} NBA 赛程", "report", content, "../", desc,
             url="report/schedule.html", script=SCHED_JS),
        encoding="utf-8")


def write_article_page(out: Path, arts: list[dict], i: int) -> None:
    a = arts[i]
    c = COL[a["kind"]]
    prev_a = arts[i - 1] if i > 0 else None     # 更新一期
    next_a = arts[i + 1] if i + 1 < len(arts) else None
    nav_cls = "article-nav two" if (prev_a and next_a) else "article-nav one"
    nav_html = f'<nav class="{nav_cls}">'
    if prev_a:
        nav_html += (f'<a class="prev" href="{esc(prev_a["slug"])}.html">'
                     f'← 更新一期：{esc(prev_a["title"])}</a>')
    if next_a:
        nav_html += (f'<a class="next" href="{esc(next_a["slug"])}.html">'
                     f'更早一期：{esc(next_a["title"])} →</a>')
    nav_html += "</nav>"
    updated_html = (f" ｜ 本文更新 {esc(a['updated'])}"
                    if a.get("updated") else "")
    # 正文页日期：战报照旧写「（美国时间）」——比分和比赛日一一对应，换算了反而
    # 和正文里的「今日」对不上；英语是按美国比赛日出的稿，换算成北京时间；
    # 文摘的 date 本来就是北京出稿日、留洋是比赛周区间，两者都原样用。
    if a["kind"] == "report":
        meta_label = a["date_label"]
    elif a["kind"] == "english" and (a.get("offseason") or a.get("placeholder")):
        # 休赛期稿 / 词库占位期的 date_label 已经是北京日期
        # （「12 月 10 日 · 休赛期」「12 月 12 日 · 词库」），原样用
        meta_label = a["date_label"]
    elif a["kind"] == "english":
        meta_label = re.sub(r"\s*比赛日\s*$", "",
                            beijing_label(a["date_label"], a["date"]))
    else:
        meta_label = a["date_label"]
    # 朗读（2026-12-05）：先用浏览器自带语音，只在英语、文摘的**最新两期**上挂，
    # 别全站铺——按钮多了烦人，而且老页面是复制过来的，结构不保证一致。
    # 哪天要换成预生成音频，只换 read.js 里的音源，这一层不用动。
    read_bar, read_script = "", ""
    read_from = READ_FROM.get(a["kind"], "")
    no_txt = re.sub(r"\D", "", str(a["slug"]))
    if read_from and no_txt and no_txt.zfill(len(read_from)) >= read_from:
        read_bar = """
      <div class="read-bar" data-read-bar hidden>
        <button class="read-btn" type="button" data-read-main>朗读全文</button>
        <button class="read-btn ghost" type="button" data-read-en hidden>只读英文</button>
        <button class="read-btn ghost" type="button" data-read-stop hidden>停止</button>
        <span class="read-status" data-read-status aria-live="polite"></span>
      </div>
      <p class="read-note" data-read-note hidden>用设备自带语音朗读，锁屏或切到后台会停。</p>"""
        read_script = '<script src="../assets/read.js" defer></script>'
    body = f"""<main class="article wrap" id="main" style="--col-color:{c['color']}">
  <div class="article-inner">
    <div class="breadcrumb"><a href="../index.html">首页</a> / <a href="./">{esc(c['name'])}</a> / {esc(a['date'])}</div>
    <header class="article-head">
      <p class="entry-kicker">{esc(c['full'])}</p>
      <h1>{esc(a['title'])}</h1>
      <p class="meta"><i>{esc(meta_label)}</i> ｜ 球不落{updated_html}</p>
    </header>{read_bar}
    <article class="article-body">{a['body']}</article>
    <div class="article-foot">{nav_html}</div>
  </div>
</main>"""
    (out / a["kind"] / f"{a['slug']}.html").write_text(
        page(a["title"], a["kind"], body, "../", a["desc"], back_home=False,
             url=a["path"], ld=ld_article(a, SITE_BASE), og_type="article",
             script=read_script),
        encoding="utf-8")


RECENT_PER_PAGE = 8          # 首页「最近更新」每页条数
RECENT_MAX_PAGES = 8         # 最多 8 页 = 最近 64 条，再早的交给栏目归档


def recent_pages(groups: dict[str, list[dict]]) -> tuple[list[list[dict]], bool]:
    """首页「最近更新」按页切分（12-07 加分页）。

    12-10 用户定：**四个栏目混在一起、按真实出稿时间倒序**，唯一的例外是
    「第 1 页至少要有一条留洋」。之前是每页固定 2 条战报 + 1 条留洋，
    于是留洋不管几点出稿都占着第三个位置，看着不像时间序。
    现在留洋一周才两期，比战报/文摘稀得多，纯按时间排会连着好几页看不到它，
    所以只兜底一次：第 1 页没有留洋时，把最近一期留洋提上来顶掉这页最旧的一条，
    被顶下来的那条顺延到第 2 页，一条都不丢。

    排序键 published_at（北京日期 + 真实出稿时刻）。
    """
    pool = sorted([a for kind in ORDER for a in groups.get(kind, [])],
                  key=published_at, reverse=True)
    # 同一期可能既有归档又有样例副本，按 (kind, slug) 去重
    dedup, seen = [], set()
    for a in pool:
        key = (a["kind"], a["slug"])
        if key in seen:
            continue
        seen.add(key)
        dedup.append(a)
    pool = dedup

    pages: list[list[dict]] = []
    if pool:
        first = pool[:RECENT_PER_PAGE]
        rest = pool[RECENT_PER_PAGE:]
        if not any(a["kind"] == "ncaa" for a in first):
            nf = next((a for a in rest if a["kind"] == "ncaa"), None)
            if nf:
                dropped = first.pop()
                first.append(nf)
                first.sort(key=published_at, reverse=True)
                rest = sorted([a for a in rest if a is not nf] + [dropped],
                              key=published_at, reverse=True)
        pages.append(first)
        while rest:
            pages.append(rest[:RECENT_PER_PAGE])
            rest = rest[RECENT_PER_PAGE:]
            if len(pages) > RECENT_MAX_PAGES:
                break

    cut = len(pages) > RECENT_MAX_PAGES
    pages = pages[:RECENT_MAX_PAGES]

    # 末页只剩一两条时并进上一页：留洋比战报稀，最后很容易扫出「就一条留洋」
    # 的一页，翻过去只有一行，像出错了。
    # 注意先 pop 再取 pages[-1]：`pages[-2] + pages.pop()` 会在 pop 之后按新的
    # 下标回写，落到的其实是倒数第三页，末页重复上一页的内容。
    if len(pages) > 1 and len(pages[-1]) <= 2:
        tail = pages.pop()
        pages[-1] = sorted(pages[-1] + tail, key=published_at, reverse=True)
    return pages, cut


def write_home(out: Path, groups: dict[str, list[dict]], base: str = "") -> None:
    # 首页展示正式域名；占位 example.com 时不显示。
    host = re.sub(r"^https?://", "", base).split("/")[0].strip()
    domain_html = ""
    if host and "example.com" not in host:
        domain_html = (
            f'<p class="site-domain">本站域名 · '
            f'<a href="{esc(base)}" target="_blank" rel="noopener">{esc(host)}</a></p>')
    cards = []
    for i, kind in enumerate(ORDER, 1):
        c = COL[kind]
        arts = groups[kind]
        latest = arts[0] if arts else None
        # 卡片上的日期：四个栏目都用北京时间、都写成 YYYY-MM-DD，别一个中文
        # 一个带时区（12-04 用户指出「时间表述不统一，看起来很怪」）。
        if latest:
            d_main, d_aside = list_label(latest)
            lab = (f'<span class="col-date">{esc(" ".join(x for x in (d_main, d_aside) if x))}</span>'
                   f'<span class="col-ttl">{esc(home_title(latest))}</span>')
        else:
            lab = "<span>暂无稿件</span>"
        cards.append(f"""<a class="col" style="--col-color:{c['color']}" href="{kind}/index.html">
  <span class="col-no">0{i}</span>
  <p class="col-kicker" style="color:{c['color']}">COLUMN 0{i}</p>
  <h3>{esc(c['full'])}</h3>
  <p>{esc(c['desc'])}</p>
  <span class="col-latest">{lab}</span>
</a>""")
    # ---- 最近更新（12-05 规则）----
    # 名额与排序见 recent_pages()。第 1 页就是首页本身，第 k 页写成
    # 根目录的 recent-pk.html（首页没有自己的目录，用 pk.html 会和栏目里的
    # p2.html 撞名，也看不出是哪个列表的第 2 页）。
    pages, has_older = recent_pages(groups)
    pages = pages or [[]]
    total_pages = len(pages)

    def home_url(k: int) -> str:
        return "index.html" if k == 1 else f"recent-p{k}.html"

    def render_recent(picked: list[dict]) -> str:
        rows: list[str] = []
        for a in picked:
            c = COL[a["kind"]]
            # 日期口径和栏目页/首页卡片统一，见 shown_date()；排序另按 published_at。
            rows.append(
                f'<li><a href="{a["url"]}">'
                f'<span class="meta">'
                f'<span class="date">{esc(shown_date(a))}</span>'
                f'<span class="tag" style="color:{c["color"]}">{esc(c["short"])}</span>'
                f'</span>'
                f'<span class="ttl">{home_list_title(a)}</span>'
                f'<span class="arrow" aria-hidden="true">→</span></a></li>')
        return "".join(rows)

    for no, picked in enumerate(pages, 1):
        listed = render_recent(picked) or '<li class="empty">暂无稿件。</li>'
        nav = pager_html(no, total_pages, home_url)
        # 封顶之后，最后一页要告诉读者「再早的在哪」——不然翻到第 8 页会以为站里
        # 只有这么点东西。链接直接进栏目归档（根目录页面，相对路径通用）。
        older = ""
        if has_older and no == total_pages and picked:
            last_day = esc(shown_date(picked[-1]))
            older = (
                f'<p class="recent-more">再往前到 {last_day}，更早的稿件按栏目看：'
                f'<a href="report/index.html">战报</a> · '
                f'<a href="english/index.html">每日篮球英语</a> · '
                f'<a href="digest/index.html">ESPN 文摘</a> · '
                f'<a href="ncaa/index.html">球员留洋</a></p>')
        if no == 1:
            body = f"""<main id="main">
  <section class="hero wrap">
    <p class="kicker">EVERY BALL COUNTS · 一球不落</p>
    <h1>比赛、英语，<br>以及海外球场上的<em>中国人</em></h1>
    <p class="dek">四个栏目，各写各的：NBA 数据战报、英语词句、ESPN 原文摘录、中国球员留洋。</p>
    {domain_html}
    <div class="rule"></div>
  </section>
  <section class="wrap">
    <div class="section-head"><h2>四个栏目</h2><span>COLUMNS / 04</span></div>
    <div class="columns">{''.join(cards)}</div>
  </section>
  <section class="recent wrap">
    <div class="section-head"><h2>最近更新</h2><span>LATEST</span></div>
    <ul class="entry-list">{listed}</ul>
    {nav}{older}
  </section>
</main>"""
            (out / "index.html").write_text(
                page("一球不落", "", body, "", ld=ld_website(SITE_BASE),
                     description="每天一份 NBA 数据战报、每日篮球英语、中国球员留洋追踪。"),
                encoding="utf-8")
        else:
            # 第 2 页起只保留列表：不重复 hero 和四栏卡，读者是顺着「下一页」来的，
            # 再放一遍大标题只会让人以为又回到了首页。
            body = f"""<main class="recent wrap" id="main">
  <div class="section-head"><h2>最近更新</h2><span>第 {no} / {total_pages} 页</span></div>
  <ul class="entry-list">{listed}</ul>
  {nav}{older}
</main>"""
            (out / home_url(no)).write_text(
                page(f"最近更新 · 第 {no} 页", "", body, "", url=home_url(no),
                     description="一球不落：NBA 数据战报、每日篮球英语、ESPN 文摘、"
                                 "中国球员留洋追踪，按出稿时间倒序。"),
                encoding="utf-8")

    # 稿件变少时（几乎不会发生）清掉多出来的旧页码，免得线上留着一页空列表
    for p in out.glob("recent-p*.html"):
        m = re.fullmatch(r"recent-p(\d+)\.html", p.name)
        if not m or int(m.group(1)) > total_pages:
            p.unlink()


def write_rss(out: Path, groups: dict[str, list[dict]], base: str) -> None:
    base = base.rstrip("/") + "/"
    items = []
    for kind in ORDER:
        for a in groups[kind]:
            items.append(a)
    items.sort(key=lambda a: a["date"], reverse=True)
    nodes = []
    for a in items[:20]:
        try:
            pub = datetime.strptime(a["date"], "%Y-%m-%d").replace(
                tzinfo=timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        except Exception:
            pub = a["date"]
        nodes.append(f"""    <item>
      <title>{esc(a['title'])}</title>
      <link>{esc(base + a['url'])}</link>
      <guid isPermaLink="true">{esc(base + a['url'])}</guid>
      <pubDate>{esc(pub)}</pubDate>
      <description>{esc(a['desc'] or a['title'])}</description>
    </item>""")
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>
  <title>一球不落 · Zyz</title>
  <link>{esc(base)}</link>
  <description>战报、每日篮球英语、中国球员留洋追踪</description>
  <language>zh-CN</language>
  <lastBuildDate>{datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")}</lastBuildDate>
  <atom:link href="{esc(base + "feed.xml")}" rel="self" type="application/rss+xml"/>
{chr(10).join(nodes)}
</channel></rss>
"""
    (out / "feed.xml").write_text(xml, encoding="utf-8")


def write_seo(out: Path, base: str, groups: dict | None = None) -> None:
    """robots.txt + sitemap.xml。

    搜索引擎对新站第一件事是「能被发现」：sitemap 列全部页面、robots 指路。
    发布台（publish.html）与原始战报（report.html）是内部页面，不进索引。
    """
    host = base.rstrip("/")
    dates = {}
    for arts in (groups or {}).values():
        for a in arts:
            dates[a["path"]] = a.get("date") or ""
    (out / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\n"
        f"Sitemap: {host}/sitemap.xml\n", encoding="utf-8")

    rows = []
    files = sorted(out.rglob("*.html"),
                   key=lambda x: ({"index.html": 0}.get(x.relative_to(out).as_posix(), 1),
                                  x.relative_to(out).as_posix()))
    for p in files:
        rel = p.relative_to(out).as_posix()
        if rel in ("publish.html", "report.html"):
            continue
        loc = host + "/" if rel == "index.html" else f"{host}/{rel}"
        lm = dates.get(rel) or ""
        if not lm:
            try:
                lm = datetime.utcfromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
            except Exception:
                lm = ""
        if rel == "index.html":
            pri, freq = "1.0", "daily"
        elif rel == "english/words.html":
            # 词库是常青页：新增一条就多一个长尾入口，但不需要每天抓
            pri, freq = "0.8", "weekly"
        elif rel in ("report/standings.html", "report/schedule.html"):
            # 排名 / 赛程每天随战报刷新，给 daily；不进主导航，权重略低于栏目首页
            pri, freq = "0.7", "daily"
        elif re.match(r"^(report|english|digest|ncaa)/index\.html$", rel):
            pri, freq = "0.8", "daily"
        elif "/" not in rel:
            pri, freq = "0.5", "monthly"
        else:
            pri, freq = "0.7", "monthly"
        rows.append(f"  <url><loc>{loc}</loc>"
                    + (f"<lastmod>{lm}</lastmod>" if lm else "")
                    + f"<changefreq>{freq}</changefreq><priority>{pri}</priority></url>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           + "\n".join(rows) + "\n</urlset>\n")
    (out / "sitemap.xml").write_text(xml, encoding="utf-8")
    print(f"  · sitemap.xml {len(rows)} 条 · robots.txt 已写")


def do_publish(out: Path) -> None:
    cfg_path = ROOT / "site.config.json"
    cfg = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            print("  ! site.config.json 解析失败，跳过发布")
            return
    cmd = str(cfg.get("publish_command") or "").strip()
    if not cmd:
        print("  · 发布接口已预留，但还没配 publish_command。")
        print("    域名申请好后，在 site.config.json 里填上传 / 推送命令，再跑一次本脚本加 --publish。")
        return
    print("  · 执行已配置的发布命令（凭据不会打印）…")
    try:
        subprocess.run(cmd, shell=True, cwd=str(ROOT), check=True)
        print("  · 发布命令执行完成")
    except subprocess.CalledProcessError as e:
        print(f"  ! 发布命令失败（退出码 {e.returncode}），本地站点已生成：{out}")


def main() -> int:
    ap = argparse.ArgumentParser(description="球不落 · 三栏目静态站生成器")
    ap.add_argument("--out", default=str(ROOT / "site"), help="输出目录，默认项目根 site/")
    ap.add_argument("--offline", action="store_true", help="不拉线上，用本地 docs/ 战报")
    ap.add_argument("--publish", action="store_true", help="生成后执行 site.config.json 里的发布命令")
    args = ap.parse_args()
    out = Path(args.out).resolve()

    print("① 收集稿件")
    groups = {
        "report": collect_report(args.offline),
        "english": collect_english(),
        "digest": collect_digest(),
        "ncaa": collect_ncaa(),
    }
    for kind in ORDER:
        print(f"  {COL[kind]['name']}: {len(groups[kind])} 篇")

    print("② 生成页面")
    # 不整目录 rmtree：既有稿件只增不减，直接覆盖写入即可；
    # 整目录删除在受保护环境里会触发批量删除拦截，也没必要。
    for kind in ORDER:
        (out / kind).mkdir(parents=True, exist_ok=True)
    assets = out / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    # 顶栏字标 12-05 换版：黑字「球不落」+ 末尾悬球（透明底），
    # 旧 wordmark-qiubuluo.png 是三字描边款，留着不删，别再挂回去。
    # 站点图标 12-05 改圆：标签页用圆形（四角透明），
    # apple-touch-icon / og:image 仍是方图 —— iOS 自己切圆角，透明区会渲染成黑色。
    for src, dst in [(BRAND / "wordmark-a.png", assets / "wordmark.png"),
                     (BRAND / "avatar-square.png", assets / "avatar.png"),
                     (BRAND / "icon-round.png", assets / "favicon.png"),
                     (BRAND / "avatar-square.png", assets / "apple-touch-icon.png"),
                     (SCRIPTS / "site_style.css", assets / "style.css"),
                     # 正文朗读脚本：只被英语/文摘最新两期引用，但文件要一直在，
                     # 否则云端重建后老页面 404（12-05 加）
                     (SCRIPTS / "read.js", assets / "read.js"),
                     # GoatCounter 统计脚本同源自托管（12-17：官方 gc.zgo.at 国内不可达）
                     (SCRIPTS / "count.js", assets / "count.js")]:
        if src.exists():
            shutil.copy2(src, dst)
        else:
            print(f"  ! 缺少素材 {src.name}")
    # 走势图按战报正文实际引用去拉：本地 docs/charts 常常是几周前的旧图
    needed = set()
    for arts in groups.values():
        for a in arts:
            needed.update(a.get("charts") or set())
    if needed:
        (out / "charts").mkdir(exist_ok=True)
        for name in sorted(needed):
            raw = fetch_bytes("charts/" + name, args.offline)
            if raw:
                (out / "charts" / name).write_bytes(raw)
            else:
                print(f"  ! 走势图缺失：{name}")
    # 浏览器直接请求 /favicon.ico 时也要拿到自有图标，别落回域名商默认图标。
    # 12-05 起用真 ICO（16/32/48），之前是把一张 PNG 改名成 .ico 糊过去。
    favicon_src = BRAND / "favicon.ico"
    if not favicon_src.exists():
        favicon_src = BRAND / "avatar-square.png"
    if favicon_src.exists():
        shutil.copy2(favicon_src, out / "favicon.ico")
    (out / ".nojekyll").write_text("", encoding="utf-8")

    cfg_path = ROOT / "site.config.json"
    base = "https://example.com"
    if cfg_path.exists():
        try:
            base = json.loads(cfg_path.read_text(encoding="utf-8")).get("base_url") or base
        except Exception:
            pass

    global SITE_BASE
    SITE_BASE = base
    write_home(out, groups, base)
    # 东西部排名：每次重建都试着拉一次 ESPN 最新排名（失败回落 samples/standings.json 缓存）。
    st_data = None
    try:
        import standings as standings_mod
        st_data = standings_mod.load()
    except Exception as e:
        print(f"  ! 东西部排名不可用：{type(e).__name__}: {e}")
    if st_data:
        write_standings(out, st_data)
    # 当日完整赛程（战报栏目页「重点比赛」卡片的链接目标）：只认最新一期战报的「下一比赛日」。
    next_info = next((a.get("tomorrow") for a in groups["report"] if a.get("tomorrow")), None)
    sched = None
    if next_info and next_info.get("status") in ("play", "idle") and next_info.get("date"):
        try:
            import schedule as schedule_mod
            sched = schedule_mod.load(str(next_info["date"]))
        except Exception as e:
            print(f"  ! 赛程不可用：{type(e).__name__}: {e}")
    # 兜底：当天战报里的「明日焦点」已把全天场次存进 latest.json（tomorrow.games），
    # ESPN 拉不到时直接用它，别让链接凭空消失。
    if not sched and next_info and next_info.get("games"):
        sched = {"date": str(next_info.get("date") or ""),
                 "fetched_at": "", "games": next_info["games"]}
    if sched and sched.get("games"):
        write_schedule(out, sched, next_info)
    for kind in ORDER:
        write_archive(out, kind, groups[kind], standings_ready=bool(st_data),
                      schedule_ready=bool(sched and sched.get("games")))
        for i, a in enumerate(groups[kind]):
            if a.get("existing"):
                # 历史战报页：正文没读进内存，绝不重写；
                # 输出目录缺这份就先从本地 docs/report/ 复制，本地也没有（本机
                # 落后于云端）就从线上原样取回，别生成空正文。
                dst = out / kind / f"{a['slug']}.html"
                src = DOCS / kind / f"{a['slug']}.html"
                if not dst.exists():
                    if src.exists() and src.resolve() != dst.resolve():
                        dst.write_bytes(src.read_bytes())
                    else:
                        raw = fetch_bytes(f"{kind}/{a['slug']}.html", args.offline)
                        if raw:
                            dst.write_bytes(raw)
                retitle(dst, f"{kind}/{a['slug']}.html", a)
                continue
            write_article_page(out, groups[kind], i)
    write_rss(out, groups, base)
    write_words(out, collect_words(), base)
    write_subscribe(out, base)
    write_seo(out, base, groups)

    # Pages 认 docs/CNAME 绑定自定义域；写进输出目录，随战报一起 push 就生效。
    # 只有真实域名才写，example.com 占位时不落文件，免得绑错域。
    host = re.sub(r"^https?://", "", base).split("/")[0].strip()
    if host and "example.com" not in host:
        (out / "CNAME").write_text(host + "\n", encoding="utf-8")
        print(f"  · 域名绑定 CNAME → {host}")

    # 页脚统一收口：邮箱居左 + 主引导页 20120122.xyz 居右（含历史页/旧档页）
    foot = normalize_footer(out)
    if foot:
        print(f"  · 页脚更新（邮箱居左+引导页链接居右）：{foot} 个页面")

    # 历史战报页是复制/回取的原文件、没走 page() 外壳；统一扫一遍补齐埋点，
    # 否则那几十篇归档页永远统计不到。
    inj = inject_analytics(out)
    if inj:
        print(f"  · 补加访问统计脚本：{inj} 个页面")

    # 12-24 主域从根域切到 nba.20120122.xyz：历史页只复制不重写，正文里的绝对地址
    # （canonical / og:url / 头图 / RSS 源）还指着旧根域，统一换掉（幂等，不碰
    # goatcounter 统计域名，因为只精确匹配带协议的旧站点地址）。
    reb = rebase_legacy_domain(out)
    if reb:
        print(f"  · 历史页旧域名改写：{reb} 个页面")

    # 换行统一成 LF（见 lf_normalize 注释）：不做这步，Windows 上重建一次
    # 全站文件字节就变，push 会把几十个「没改」的页面重传。
    fixed = lf_normalize(out)
    if fixed:
        print(f"  · 换行统一 LF：{fixed} 个文件")

    # 首页「最近更新」的第 2..N 页也各算一个页面（recent-p2.html…）
    total = (sum(len(v) for v in groups.values()) + 7
             + len(list(out.glob("recent-p*.html"))))   # 8 = 首页+归档+词库+订阅+排名+赛程
    print(f"  · 共 {total} 个页面 → {out}")
    print(f"  · 本地预览：{out / 'index.html'}")
    if args.publish:
        do_publish(out)
    return 0


def normalize_footer(out: pathlib.Path) -> int:
    """全站页脚收口（12-25）：联系邮箱居左 + 主引导页 20120122.xyz 居右。

    扫输出目录所有 HTML（历史页、不进 groups 的旧档页也覆盖），幂等：
      1. 有页脚但缺邮箱的老页 → 在 </div></footer> 前补旧式邮箱行；
      2. span.foot-mail（独占一行、居中）→ div.foot-bottom（左右一行）；
      3. 引导页链接若被 rebase 误改成了主站域名 → 改回 GUIDE_URL。
    """
    n = 0
    for p in out.rglob("*.html"):
        if not p.is_file():
            continue
        s = p.read_text(encoding="utf-8")
        if "</div></footer>" not in s:
            continue
        old = s
        if 'class="foot-bottom"' not in s:
            if "rizzot@163.com" not in s:
                s = s.replace("</div></footer>",
                              OLD_FOOT_MAIL + "\n</div></footer>", 1)
            s = s.replace('</span>\n\n  <span class="foot-mail">',
                          '</span>\n  <span class="foot-mail">')
            s = re.sub(
                r'[ \t]*<span class="foot-mail">联系邮箱 · <a href="mailto:[^"]+">[^<]+</a></span>',
                FOOT_BOTTOM, s, count=1)
        # 12-25 用户定：去掉「项目入口 ·」前缀，只留 20120122.xyz（已有新版也归一，幂等）
        s = re.sub(
            r'<span>(?:项目入口 · )?<a href="[^"]+">20120122\.xyz</a></span>',
            f'<span>{GUIDE_LINK}</span>', s)
        if s != old:
            p.write_text(s, encoding="utf-8", newline="\n")
            n += 1
    return n


LEGACY_SITE_BASE = "https://20120122.xyz"


def rebase_legacy_domain(out: pathlib.Path) -> int:
    """把输出目录 HTML 里写死的旧站点根地址换成当前 SITE_BASE（12-24 换主域用）。

    历史页（不重写正文的那批）里的 canonical / og:url / JSON-LD 是当时生成的，
    这里只替换带协议的绝对地址，不碰 `20120122.goatcounter.com` 这类别的域名。
    幂等，重复跑不叠加。
    """
    new_base = SITE_BASE.rstrip("/")
    if new_base == LEGACY_SITE_BASE:
        return 0
    n = 0
    # 页脚「20120122.xyz」链接的是根域引导页，不是旧站点遗留地址，
    # 先占位挡住，不能跟着 rebase 成主站域名（12-25 实测会被误伤）。
    guard = "\x00GUIDE_LINK\x00"
    for p in out.rglob("*.html"):
        if not p.is_file():
            continue
        s = p.read_text(encoding="utf-8")
        masked = s.replace(GUIDE_LINK, guard)
        if LEGACY_SITE_BASE not in masked:
            continue
        s2 = masked.replace(LEGACY_SITE_BASE + "/", new_base + "/")
        s2 = s2.replace('"' + LEGACY_SITE_BASE + '"', '"' + new_base + '"')
        s2 = s2.replace(guard, GUIDE_LINK)
        if s2 != s:
            p.write_text(s2, encoding="utf-8", newline="\n")
            n += 1
    return n


def inject_analytics(out: pathlib.Path) -> int:
    """给输出目录里所有 HTML 统一 GoatCounter 埋点（版本变更时替换旧片段）。

    路径按页面深度给相对前缀：根目录 assets/count.js，下一级 ../assets/count.js。
    旧的 https://gc.zgo.at/count.js 片段也在这一步整条换成同源版本。
    """
    n = 0
    for p in out.rglob("*.html"):
        if not p.is_file():
            continue
        s = p.read_text(encoding="utf-8")
        if "</head>" not in s:
            continue
        depth = len(p.relative_to(out).parts) - 1
        snippet = analytics_snippet("../" * depth)
        old_s = s
        s = re.sub(r'<script\b[^>]*data-goatcounter=[^>]*></script>',
                   lambda _m: snippet, s, count=1)
        if "data-goatcounter" not in s:
            s = s.replace("</head>", snippet + "\n</head>", 1)
        if s != old_s:
            p.write_text(s, encoding="utf-8", newline="\n")
            n += 1
    return n


def lf_normalize(out: pathlib.Path) -> int:
    """把输出目录里的文本文件统一成 LF 换行，返回改动的文件数。

    为什么必须这步：write_text 在 Windows 上会把 \\n 落成 \\r\\n，而线上是
    Linux（Actions 重建）吐的 LF。同一份内容两种字节，site_push 按原始字节
    比 blob sha，就会把全站 40 多个文件都当成「有改动」重传一遍——真正的改动
    淹没在里面，也让人误以为「本地总跟线上不一致」（12-08 查明）。
    """
    n = 0
    for p in out.rglob("*"):
        if not p.is_file():
            continue
        # CNAME 没有后缀，不在 LF_EXTS 里，但它在站点根、Pages 直接读——
        # Windows 落成 CRLF 后，site_push 每次都比出「有改动」（12-11 发现）。
        if p.suffix.lower() not in LF_EXTS and p.name != "CNAME":
            continue
        raw = p.read_bytes()
        if b"\r\n" in raw:
            p.write_bytes(raw.replace(b"\r\n", b"\n"))
            n += 1
    return n


if __name__ == "__main__":
    sys.exit(main())
