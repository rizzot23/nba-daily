#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""访问日报：拉取前一天的访问统计，生成邮件并发到邮箱。

数据来源：GoatCounter 的 CSV 导出接口（POST /api/v0/export → 轮询 → 下载 gzip）。
需要在 GoatCounter 后台打开「Individual pageviews」（否则导不出单条访问），
并给 API Token 勾上 Export 权限。

用法：
  python scripts/visit_report.py --dry-run            # 不联网、不发信，用内置示例数据出样例
  python scripts/visit_report.py --dry-run --input x.json
  python scripts/visit_report.py --date 2026-12-15 --send   # 真跑：拉 GoatCounter → 发 163 邮件
  python scripts/visit_report.py --date 2026-12-15 --test   # 发一封测试邮件（不记已发送）

环境变量（GitHub Actions Secrets）：
  GOATCOUNTER_SITE   站点代码，如 20120122（对应 20120122.goatcounter.com）
  GOATCOUNTER_TOKEN  GoatCounter 后台 → API 里生成的 token（需 Export 权限）
  MAIL_FROM          发件人，rizzot@163.com
  MAIL_TO            收件人，多个用英文逗号分隔；默认 rizzot@163.com,zhangzheng6@cmbc.com.cn
  MAIL_PASS          163 客户端授权码（不是登录密码）
"""
from __future__ import annotations

import argparse
import csv
import gzip
import html
import io
import json
import os
import re
import smtplib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BJ = timezone(timedelta(hours=8))
TMP = ROOT / ".workbuddy" / "tmp"
STATE = ROOT / "samples" / "archive" / "visit-report-sent.json"

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

COLUMNS = [
    ("战报", "#c2410c"),
    ("每日英语", "#3f70ab"),
    ("ESPN 文摘", "#6b4ea8"),
    ("留洋", "#1f6b58"),
    ("首页与其他", "#8e5f36"),
]

MAX_VISITS = 30  # 邮件里「最近访客明细（逐条）」最多列多少条
MAX_DEVICES = 12  # 邮件里「最近不同设备」最多列多少台
RECENT_DAYS = 7  # 「最近不同设备」往前看几天（含报告日当天）

# 国家/地区代码 → 中文（只列常见，其余按代码显示）
COUNTRY_ZH = {
    "CN": "中国", "HK": "中国香港", "MO": "中国澳门", "TW": "中国台湾",
    "US": "美国", "JP": "日本", "KR": "韩国", "SG": "新加坡", "MY": "马来西亚",
    "GB": "英国", "CA": "加拿大", "AU": "澳大利亚", "NZ": "新西兰",
    "DE": "德国", "FR": "法国", "NL": "荷兰", "RU": "俄罗斯", "IN": "印度",
    "TH": "泰国", "VN": "越南", "ID": "印度尼西亚", "PH": "菲律宾",
    "IT": "意大利", "ES": "西班牙", "BR": "巴西", "MX": "墨西哥",
}

# 中国省级行政区代码 → 简称（GoatCounter 地区按 ISO-3166-2）
CN_REGION = {
    "BJ": "北京", "TJ": "天津", "HE": "河北", "SX": "山西", "NM": "内蒙古",
    "LN": "辽宁", "JL": "吉林", "HL": "黑龙江", "SH": "上海", "JS": "江苏",
    "ZJ": "浙江", "AH": "安徽", "FJ": "福建", "JX": "江西", "SD": "山东",
    "HA": "河南", "HB": "湖北", "HN": "湖南", "GD": "广东", "GX": "广西",
    "HI": "海南", "CQ": "重庆", "SC": "四川", "GZ": "贵州", "YN": "云南",
    "XZ": "西藏", "SN": "陕西", "GS": "甘肃", "QH": "青海", "NX": "宁夏",
    "XJ": "新疆", "TW": "台湾", "HK": "香港", "MO": "澳门",
}


# ------------------------------------------------------------------ 示例数据

SAMPLE_DATA = {
    "date": "2026-12-15",
    "pv": 412,
    "uv": 268,
    "pv_prev": 380,
    "uv_prev": 251,
    "pages": [
        {"path": "/report.html", "title": "今日战报", "pv": 62, "uv": 51},
        {"path": "/report/2026-12-14.html", "title": "战报 · 12-14", "pv": 48, "uv": 40},
        {"path": "/english/021.html", "title": "每日篮球英语 021 期", "pv": 44, "uv": 37},
        {"path": "/digest/013.html", "title": "ESPN 文摘 013 期", "pv": 39, "uv": 33},
        {"path": "/ncaa/2026-12-09_2026-12-11.html", "title": "留洋追踪 · 12-09 — 12-11", "pv": 31, "uv": 26},
        {"path": "/english/", "title": "每日篮球英语 · 栏目页", "pv": 28, "uv": 22},
        {"path": "/report/index.html", "title": "战报 · 往期列表", "pv": 24, "uv": 19},
        {"path": "/index.html", "title": "首页", "pv": 22, "uv": 18},
    ],
    "columns": {"战报": 156, "每日英语": 121, "ESPN 文摘": 78, "留洋": 43, "首页与其他": 14},
    "refs": [
        {"name": "直接访问", "pv": 236},
        {"name": "微信", "pv": 79},
        {"name": "百度", "pv": 41},
        {"name": "必应", "pv": 25},
        {"name": "豆瓣", "pv": 18},
        {"name": "其他来源", "pv": 13},
    ],
    "devices": {"手机": 193, "桌面": 67, "平板": 8},
    "visits": [
        {"time": "23:41", "path": "/report.html", "title": "今日战报", "ref": "直接访问", "location": "中国 · 广东", "device": "iOS 18 · Safari · 390px", "new": False},
        {"time": "23:18", "path": "/english/021.html", "title": "每日篮球英语 021 期", "ref": "微信", "location": "中国 · 广东", "device": "Android 14 · Chrome · 412px", "new": True},
        {"time": "22:47", "path": "/digest/013.html", "title": "ESPN 文摘 013 期", "ref": "微信", "location": "中国 · 北京", "device": "iOS 18 · Safari · 430px", "new": False},
        {"time": "22:20", "path": "/report/2026-12-14.html", "title": "战报 · 12-14", "ref": "百度", "location": "中国 · 上海", "device": "Windows 11 · Edge · 1440px", "new": True},
        {"time": "21:52", "path": "/ncaa/2026-12-09_2026-12-11.html", "title": "留洋追踪 · 12-09 — 12-11", "ref": "豆瓣", "location": "中国 · 浙江", "device": "iOS 17 · Safari · 375px", "new": False},
        {"time": "21:09", "path": "/english/", "title": "每日篮球英语 · 栏目页", "ref": "直接访问", "location": "中国 · 江苏", "device": "Android 13 · Chrome · 393px", "new": False},
        {"time": "20:33", "path": "/report/index.html", "title": "战报 · 往期列表", "ref": "必应", "location": "美国", "device": "macOS 15 · Safari · 1512px", "new": True},
        {"time": "19:48", "path": "/index.html", "title": "首页", "ref": "直接访问", "location": "中国 · 四川", "device": "Android 14 · Chrome · 360px", "new": False},
    ],
    "recent_devices": [
        {"time": "23:41", "device": "iOS 18 · Safari · 390px", "location": "中国 · 广东", "ref": "直接访问",
         "title": "今日战报", "path": "/report.html", "col": "战报", "pv": 18},
        {"time": "12-17 22:20", "device": "Windows 11 · Edge · 1440px", "location": "中国 · 北京", "ref": "百度",
         "title": "首页", "path": "/index.html", "col": "首页与其他", "pv": 3},
        {"time": "12-16 21:09", "device": "Android 14 · Chrome · 412px", "location": "中国 · 上海", "ref": "微信",
         "title": "每日篮球英语 021 期", "path": "/english/021.html", "col": "每日英语", "pv": 2},
        {"time": "12-14 20:33", "device": "macOS 15 · Safari · 1512px", "location": "中国 · 浙江", "ref": "豆瓣",
         "title": "ESPN 文摘 013 期", "path": "/digest/013.html", "col": "ESPN 文摘", "pv": 1},
    ],
    "recent_devices_total": 4,
    "visit_total": 412,
    "stats_note": "",
}


# ------------------------------------------------------------------ 数据归类

def classify(path: str) -> str:
    p = (path or "/").lower()
    if p.startswith("/report"):
        return "战报"
    if p.startswith("/english"):
        return "每日英语"
    if p.startswith("/digest"):
        return "ESPN 文摘"
    if p.startswith("/ncaa"):
        return "留洋"
    return "首页与其他"


def friendly_title(path: str, fallback: str = "") -> str:
    """把路径翻成站点里的中文标题（GoatCounter 导出的 Title 可能为空）。"""
    p = path or "/"
    if p in ("/", "/index.html"):
        return "首页"
    if p in ("/report.html", "/report"):
        return "今日战报"
    if p.startswith("/report/"):
        m = re.match(r"/report/(\d{4})-(\d{2})-(\d{2})\.html$", p)
        if m:
            return f"战报 · {m.group(2)}-{m.group(3)}"
        return "战报 · 往期列表"
    if p in ("/english/", "/english/index.html", "/english"):
        return "每日篮球英语 · 栏目页"
    if p.startswith("/english/"):
        m = re.match(r"/english/(\d+)\.html$", p)
        return f"每日篮球英语 {m.group(1)} 期" if m else "每日篮球英语"
    if p in ("/digest/", "/digest/index.html", "/digest"):
        return "ESPN 文摘 · 栏目页"
    if p.startswith("/digest/"):
        m = re.match(r"/digest/(\d+)\.html$", p)
        return f"ESPN 文摘 {m.group(1)} 期" if m else "ESPN 文摘"
    if p in ("/ncaa/", "/ncaa/index.html", "/ncaa"):
        return "留洋追踪 · 栏目页"
    if p.startswith("/ncaa/"):
        return "留洋追踪"
    if p.startswith("/assets/") or p.endswith((".css", ".js", ".png", ".jpg", ".svg", ".ico")):
        return fallback or p
    return fallback or p


def pct(part: float, total: float) -> float:
    return (part / total * 100) if total else 0.0


def delta(now: int, prev: int) -> tuple[str, str]:
    """返回（符号文本, 方向）：'▲ 8.4%' / '▼ 3.1%' / '持平'。"""
    if not prev:
        return ("—", "flat")
    diff = (now - prev) / prev * 100
    if abs(diff) < 0.05:
        return ("与前一天持平", "flat")
    arrow = "▲" if diff > 0 else "▼"
    return (f"{arrow} {abs(diff):.1f}%", "up" if diff > 0 else "down")


def ref_display(ref: str, scheme: str = "") -> str:
    """把 GoatCounter 的 referrer 翻成人能看懂的名字。"""
    ref = (ref or "").strip()
    if not ref or scheme == "g":
        return "直接访问"
    low = ref.lower()
    known = [
        ("google", "Google"), ("baidu.", "百度"), ("baidu.com", "百度"),
        ("bing.", "必应"), ("bing.com", "必应"), ("so.com", "360 搜索"),
        ("sogou", "搜狗"), ("sm.cn", "神马搜索"), ("duckduckgo", "DuckDuckGo"),
        ("weixin", "微信"), ("wechat", "微信"), ("qq.com", "微信/QQ"),
        ("douban", "豆瓣"), ("weibo", "微博"), ("zhihu", "知乎"),
        ("toutiao", "今日头条"), ("xiaohongshu", "小红书"), ("xhslink", "小红书"),
    ]
    for k, name in known:
        if k in low:
            return name
    if scheme == "c":
        return "活动/参数"
    if scheme == "o":
        return "其他应用"
    # 纯域名
    host = urllib.parse.urlparse(low).hostname if "://" in low else low.split("/")[0]
    if host:
        return host[4:] if host.startswith("www.") else host
    return "其他来源"


def location_display(loc: str) -> str:
    loc = (loc or "").strip()
    if not loc:
        return "未知地区"
    code = loc.upper()
    country, _, region = code.partition("-")
    if country == "CN":
        if region and region in CN_REGION:
            return f"中国 · {CN_REGION[region]}"
        return "中国"
    if country in ("HK", "MO", "TW"):
        return COUNTRY_ZH.get(country, country) + (f" · {CN_REGION[region]}" if region in CN_REGION else "")
    name = COUNTRY_ZH.get(country, country)
    return name + (f" · {region}" if region else "")


def _parse_dt(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    s2 = s.replace(" ", "T", 1)
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(.*)$", s2)
    if m:
        frac = (m.group(2) or "")[:6].ljust(6, "0")
        s2 = f"{m.group(1)}.{frac}{m.group(3)}" if frac.strip("0") else m.group(1) + m.group(3)
    try:
        dt = datetime.fromisoformat(s2)
    except Exception:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s[:len(fmt) + 4].strip(), fmt)
                break
            except Exception:
                continue
        else:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BJ)
    return dt.astimezone(BJ)


def device_label(system: str, browser: str, size: str) -> str:
    parts = []
    if (system or "").strip():
        parts.append(system.strip())
    if (browser or "").strip():
        parts.append(browser.strip())
    w = ""
    raw = (size or "").strip()
    if raw:
        first = raw.split(",")[0].strip()
        if first and first != "0":
            w = f"{first}px"
    if w:
        parts.append(w)
    return " · ".join(parts) if parts else "未知设备"


def device_kind(system: str, size: str) -> str:
    sys_l = (system or "").lower()
    w = 0
    try:
        w = int((size or "0").split(",")[0])
    except Exception:
        w = 0
    if "ipad" in sys_l or ("ios" in sys_l and w >= 768):
        return "平板"
    if any(k in sys_l for k in ("ios", "android", "iphone", "ipad", "mobile")):
        return "手机"
    if sys_l:
        return "桌面"
    return "未知"


# ------------------------------------------------------------------ 纯文本版

def render_text(d: dict) -> str:
    date = d["date"]
    wd = WEEKDAYS[datetime.strptime(date, "%Y-%m-%d").weekday()]
    pv, uv = d["pv"], d["uv"]
    per = (pv / uv) if uv else 0
    pv_d, _ = delta(pv, d.get("pv_prev") or 0)
    uv_d, _ = delta(uv, d.get("uv_prev") or 0)
    lines = [
        f"一球不落 · 访问日报（{date} {wd}）",
        "=" * 38,
        f"浏览量（PV）：{pv}  {pv_d}",
        f"访客（UV）：{uv}  {uv_d}",
        f"人均浏览：{per:.2f} 页",
        "",
        "【栏目分布】",
    ]
    for name, _ in COLUMNS:
        v = d["columns"].get(name, 0)
        lines.append(f"  {name}：{v}（{pct(v, pv):.0f}%）")
    lines += ["", f"【热门页面 Top {len(d['pages'])}】"]
    for i, pg in enumerate(d["pages"], 1):
        lines.append(f"  {i:>2}. {pg['title']}  {pg['pv']} 次 / {pg['uv']} 人")
        lines.append(f"      {pg['path']}")

    if "recent_devices" in d:
        recent_devs = d.get("recent_devices") or []
        recent_total = d.get("recent_devices_total", len(recent_devs))
        lines += ["", f"【最近不同设备（近 {RECENT_DAYS} 天，共 {recent_total} 台，按最近访问排序）】"]
        if recent_devs:
            for dv in recent_devs:
                lines.append(
                    f"  {dv['time']}  {dv['device']} ｜ {dv['location']} ｜ {dv['ref']}"
                    f" ｜ 近 {RECENT_DAYS} 天 {dv.get('pv', 1)} 次")
                lines.append(
                    f"          最近页面：[{dv.get('col') or classify(dv.get('path', '/'))}]"
                    f" {dv['title']}  {dv['path']}")
            if recent_total > len(recent_devs):
                lines.append(f"  …… 另有 {recent_total - len(recent_devs)} 台更早的设备未列出")
        else:
            lines.append(f"  近 {RECENT_DAYS} 天没有记录到访问。")

    visits = d.get("visits") or []
    lines += ["", f"【最近访客明细（逐条：共 {d.get('visit_total', len(visits))} 次浏览，列最近 {len(visits)} 条）】"]
    if visits:
        for v in visits:
            new = " [新访客]" if v.get("new") else ""
            lines.append(f"  {v['time']}  {v['title']}{new}")
            lines.append(f"         {v['ref']} · {v['location']} · {v['device']}")
    else:
        lines.append("  当天没有记录到访问。")

    refs = d.get("refs") or []
    if refs:
        lines += ["", "【来源汇总】"]
        for r in refs:
            lines.append(f"  {r['name']}：{r['pv']}（{pct(r['pv'], pv):.0f}%）")

    devices = d.get("devices") or {}
    dev_total = sum(devices.values()) or 0
    if dev_total:
        lines += ["", "【设备】"]
        for k, v in devices.items():
            lines.append(f"  {k}：{v}（{pct(v, dev_total):.0f}%）")

    if d.get("stats_note"):
        lines += ["", f"注：{d['stats_note']}"]

    lines += [
        "",
        "-" * 38,
        "数据来自 GoatCounter 前端埋点（无 Cookie）：只统计执行了 JS 的浏览器访问，",
        "不含 RSS 阅读器、爬虫与接口请求；广告拦截会造成少量漏计。",
        "GoatCounter 不保存 IP 与设备型号，「地区」来自 IP 归属地推断，「设备」为系统/浏览器/屏幕宽度。",
        "每天北京时间 00:17 后自动发送；0 访问也会发一封。",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ HTML 版（邮件内联样式）

def render_html(d: dict, banner: str = "") -> str:
    date = d["date"]
    dt = datetime.strptime(date, "%Y-%m-%d")
    wd = WEEKDAYS[dt.weekday()]
    title_day = f"{dt.month} 月 {dt.day} 日"
    pv, uv = d["pv"], d["uv"]
    per = (pv / uv) if uv else 0
    pv_d, pv_dir = delta(pv, d.get("pv_prev") or 0)
    uv_d, uv_dir = delta(uv, d.get("uv_prev") or 0)

    dcol = {"up": "#1f6b58", "down": "#b45309", "flat": "#6f6a74"}

    # 栏目分布条
    col_rows = []
    for name, color in COLUMNS:
        v = d["columns"].get(name, 0)
        w = min(100, pct(v, pv))
        col_rows.append(f"""
        <tr>
          <td style="padding:7px 12px 7px 0;width:92px;font-size:13px;color:#23212a;white-space:nowrap;">
            <span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:{color};margin-right:6px;"></span>{html.escape(name)}
          </td>
          <td style="padding:7px 0;vertical-align:middle;">
            <div style="background:#f1ebe3;border-radius:3px;height:8px;width:100%;">
              <div style="background:{color};border-radius:3px;height:8px;width:{w:.1f}%;"></div>
            </div>
          </td>
          <td style="padding:7px 0 7px 12px;width:78px;text-align:right;font-size:13px;color:#23212a;font-family:Georgia,'Times New Roman',serif;white-space:nowrap;">{v} <span style="color:#8b8490;font-size:12px;">{pct(v, pv):.0f}%</span></td>
        </tr>""")
    col_html = "".join(col_rows)

    # 热门页面
    page_rows = []
    for i, pg in enumerate(d["pages"], 1):
        col = classify(pg["path"])
        ccolor = dict(COLUMNS).get(col, "#8e5f36")
        page_rows.append(f"""
        <tr>
          <td style="padding:11px 8px 11px 0;width:24px;font-size:13px;color:#9a9199;font-family:Georgia,'Times New Roman',serif;vertical-align:top;">{i}</td>
          <td style="padding:11px 8px 11px 0;vertical-align:top;">
            <div style="font-size:14px;color:#23212a;font-weight:600;line-height:1.45;">{html.escape(pg['title'])}</div>
            <div style="font-size:12px;color:#8b8490;line-height:1.5;margin-top:2px;word-break:break-all;">{html.escape(pg['path'])}
              <span style="color:{ccolor};margin-left:6px;">· {col}</span>
            </div>
          </td>
          <td style="padding:11px 0 11px 8px;width:58px;text-align:right;font-size:14px;color:#23212a;font-family:Georgia,'Times New Roman',serif;white-space:nowrap;vertical-align:top;">{pg['pv']}<div style="font-size:11px;color:#9a9199;font-family:-apple-system,'PingFang SC',sans-serif;font-weight:400;margin-top:1px;">浏览</div></td>
          <td style="padding:11px 0 11px 6px;width:58px;text-align:right;font-size:14px;color:#5f5965;font-family:Georgia,'Times New Roman',serif;white-space:nowrap;vertical-align:top;">{pg['uv']}<div style="font-size:11px;color:#9a9199;font-family:-apple-system,'PingFang SC',sans-serif;font-weight:400;margin-top:1px;">访客</div></td>
        </tr>""")
    pages_html = "".join(page_rows)

    # 来源汇总（紧凑一行）
    refs = d.get("refs") or []
    ref_chips = " · ".join(
        f'<span style="color:#23212a;">{html.escape(r["name"])}</span> '
        f'<b style="font-family:Georgia,serif;color:#8e5f36;">{r["pv"]}</b>'
        for r in refs)

    # 设备汇总
    devices = d.get("devices") or {}
    dev_total = sum(devices.values()) or 0
    dev_chips = " · ".join(
        f'<span style="color:#23212a;">{html.escape(k)}</span> '
        f'<b style="font-family:Georgia,serif;color:#8e5f36;">{v}</b>'
        f'<span style="color:#9a9199;font-size:11px;">（{pct(v, dev_total):.0f}%）</span>'
        for k, v in devices.items() if v)

    # 最近访客明细
    visits = d.get("visits") or []
    visit_rows = []
    for v in visits:
        col = classify(v["path"])
        ccolor = dict(COLUMNS).get(col, "#8e5f36")
        new_badge = (
            ' <span style="display:inline-block;background:#fff1e0;color:#b85c16;'
            'border-radius:3px;padding:0 5px;font-size:10.5px;line-height:16px;'
            'vertical-align:1px;font-weight:600;">新</span>'
            if v.get("new") else "")
        visit_rows.append(f"""
        <tr>
          <td style="padding:9px 10px 9px 0;width:42px;font-size:12.5px;color:#9a9199;font-family:Georgia,'Times New Roman',serif;vertical-align:top;white-space:nowrap;">{html.escape(v['time'])}</td>
          <td style="padding:9px 0;border-bottom:1px solid #f4eee6;vertical-align:top;">
            <div style="font-size:13.5px;color:#23212a;font-weight:600;line-height:1.45;">
              <span style="color:{ccolor};font-weight:600;">[{col}]</span> {html.escape(v['title'])}{new_badge}
            </div>
            <div style="font-size:12px;color:#8b8490;line-height:1.55;margin-top:2px;word-break:break-word;">
              {html.escape(v['ref'])} · {html.escape(v['location'])} · {html.escape(v['device'])}
            </div>
            <div style="font-size:11px;color:#b3a595;line-height:1.4;margin-top:1px;word-break:break-all;">{html.escape(v['path'])}</div>
          </td>
        </tr>""")
    visits_html = "".join(visit_rows) if visit_rows else (
        '<tr><td style="padding:10px 0;font-size:13px;color:#9a9199;">当天没有记录到访问。</td></tr>')

    # 最近不同设备（按设备去重，每台只取最近一次；不受「最近访客明细」只列 30 条的影响）
    recent_devs = d.get("recent_devices") or []
    recent_total = d.get("recent_devices_total", len(recent_devs))
    rd_rows = []
    for dv in recent_devs:
        col = dv.get("col") or classify(dv.get("path", "/"))
        ccolor = dict(COLUMNS).get(col, "#8e5f36")
        rd_rows.append(f"""
        <tr>
          <td style="padding:9px 10px 9px 0;width:82px;font-size:12.5px;color:#9a9199;font-family:Georgia,'Times New Roman',serif;vertical-align:top;white-space:nowrap;">{html.escape(dv['time'])}</td>
          <td style="padding:9px 0;border-bottom:1px solid #f4eee6;vertical-align:top;">
            <div style="font-size:13.5px;color:#23212a;font-weight:600;line-height:1.45;">
              <span style="color:{ccolor};font-weight:600;">[{html.escape(col)}]</span> {html.escape(dv['title'])}
            </div>
            <div style="font-size:12px;color:#8b8490;line-height:1.55;margin-top:2px;word-break:break-word;">
              <span style="color:#23212a;font-weight:600;">{html.escape(dv['device'])}</span> · {html.escape(dv['location'])} · {html.escape(dv['ref'])} · 近 {RECENT_DAYS} 天 <b style="font-family:Georgia,serif;color:#8e5f36;">{dv.get('pv', 1)}</b> 次
            </div>
            <div style="font-size:11px;color:#b3a595;line-height:1.4;margin-top:1px;word-break:break-all;">{html.escape(dv['path'])}</div>
          </td>
        </tr>""")
    if rd_rows:
        rd_body = "".join(rd_rows)
        if recent_total > len(recent_devs):
            rd_body += (f'<tr><td colspan="2" style="padding:8px 0;font-size:11.5px;color:#9a9199;">'
                        f'另有 {recent_total - len(recent_devs)} 台更早的设备未列出。</td></tr>')
    else:
        rd_body = (f'<tr><td colspan="2" style="padding:10px 0;font-size:13px;color:#9a9199;">'
                   f'近 {RECENT_DAYS} 天没有记录到访问。</td></tr>')
    if "recent_devices" in d:
        recent_dev_block = f"""
    <!-- 最近不同设备 -->
    <tr><td style="padding:0 0 22px 0;">
      <div style="font-size:14px;font-weight:700;color:#23212a;letter-spacing:.3px;margin-bottom:6px;padding-bottom:7px;border-bottom:1px solid #f1ebe3;">最近不同设备
        <span style="float:right;font-size:11.5px;font-weight:400;color:#9a9199;">近 {RECENT_DAYS} 天共 {recent_total} 台 · 每台取最近一次</span>
      </div>
      <div style="font-size:12px;color:#8b8490;line-height:1.75;margin:0 0 6px 0;">按 系统 · 浏览器 · 屏幕宽度 · 地区 去重，同一台设备刷很多次也只占一行；逐条明细在下面。</div>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{rd_body}</table>
    </td></tr>"""
    else:
        recent_dev_block = ""

    if banner:
        sample_banner = f"""
      <tr><td style="padding:0 0 0 0;">
        <div style="background:#fff4e5;border:1px dashed #d9925a;border-radius:8px;padding:9px 14px;margin:0 0 18px 0;font-size:12px;color:#8e5f36;line-height:1.6;">
          {html.escape(banner)}
        </div>
      </td></tr>"""
    else:
        sample_banner = ""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>一球不落 · 访问日报 {date}</title>
</head>
<body style="margin:0;padding:0;background:#f4efe7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f4efe7;padding:24px 12px;">
  <tr><td align="center">
  <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;background:#fffdf9;border:1px solid #e7dfd5;border-radius:12px;padding:28px 30px;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif;color:#23212a;">
    <tr><td style="padding:0 0 16px 0;border-bottom:1px solid #f1ebe3;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
        <td style="font-size:15px;letter-spacing:1px;color:#8e5f36;font-weight:700;">一球不落 <span style="font-size:10px;letter-spacing:1.6px;color:#b3a595;font-weight:600;margin-left:4px;">EVERY BALL COUNTS</span></td>
        <td align="right" style="font-size:12px;color:#8b8490;">每日访问日报</td>
      </tr></table>
    </td></tr>
    {sample_banner}
    <tr><td style="padding:20px 0 18px 0;">
      <div style="font-family:Georgia,'Songti SC','Noto Serif SC',serif;font-size:26px;line-height:1.25;color:#23212a;font-weight:700;">{title_day}，站点来了 <span style="color:#cb742f;">{uv}</span> 位访客</div>
      <div style="font-size:13px;color:#8b8490;margin-top:8px;">{date} · {wd} · 北京时间 00:00–24:00</div>
    </td></tr>

    <!-- KPI -->
    <tr><td style="padding:0 0 22px 0;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#faf6ef;border:1px solid #efe6da;border-radius:10px;">
        <tr>
          <td width="33%" style="padding:16px 14px;border-right:1px solid #efe6da;">
            <div style="font-size:12px;color:#8b8490;letter-spacing:.5px;">浏览量 PV</div>
            <div style="font-family:Georgia,'Times New Roman',serif;font-size:30px;line-height:1.15;color:#23212a;margin:6px 0 4px;">{pv}</div>
            <div style="font-size:12px;color:{dcol[pv_dir]};font-weight:600;">{pv_d} <span style="font-weight:400;color:#9a9199;">较前一日</span></div>
          </td>
          <td width="34%" style="padding:16px 14px;border-right:1px solid #efe6da;">
            <div style="font-size:12px;color:#8b8490;letter-spacing:.5px;">访客 UV</div>
            <div style="font-family:Georgia,'Times New Roman',serif;font-size:30px;line-height:1.15;color:#23212a;margin:6px 0 4px;">{uv}</div>
            <div style="font-size:12px;color:{dcol[uv_dir]};font-weight:600;">{uv_d} <span style="font-weight:400;color:#9a9199;">较前一日</span></div>
          </td>
          <td width="33%" style="padding:16px 14px;">
            <div style="font-size:12px;color:#8b8490;letter-spacing:.5px;">人均浏览</div>
            <div style="font-family:Georgia,'Times New Roman',serif;font-size:30px;line-height:1.15;color:#23212a;margin:6px 0 4px;">{per:.2f}</div>
            <div style="font-size:12px;color:#9a9199;">页 / 人</div>
          </td>
        </tr>
      </table>
    </td></tr>

    <!-- 栏目分布 -->
    <tr><td style="padding:0 0 22px 0;">
      <div style="font-size:14px;font-weight:700;color:#23212a;letter-spacing:.3px;margin-bottom:10px;padding-bottom:7px;border-bottom:1px solid #f1ebe3;">按栏目看，浏览落在哪</div>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{col_html}</table>
    </td></tr>

    <!-- 热门页面 -->
    <tr><td style="padding:0 0 22px 0;">
      <div style="font-size:14px;font-weight:700;color:#23212a;letter-spacing:.3px;margin-bottom:4px;">热门页面 Top {len(d['pages'])}</div>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{pages_html}</table>
    </td></tr>
    {recent_dev_block}

    <!-- 最近访客明细 -->
    <tr><td style="padding:0 0 22px 0;">
      <div style="font-size:14px;font-weight:700;color:#23212a;letter-spacing:.3px;margin-bottom:6px;padding-bottom:7px;border-bottom:1px solid #f1ebe3;">最近访客明细（逐条）
        <span style="float:right;font-size:11.5px;font-weight:400;color:#9a9199;">共 {d.get('visit_total', len(visits))} 次浏览 · 列最近 {len(visits)} 条</span>
      </div>
      {('<div style="font-size:12px;color:#8b8490;line-height:1.75;margin:0 0 6px 0;">来源：' + ref_chips + '</div>') if ref_chips else ''}
      {('<div style="font-size:12px;color:#8b8490;line-height:1.75;margin:0 0 8px 0;">设备：' + dev_chips + '</div>') if dev_chips else ''}
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{visits_html}</table>
    </td></tr>

    <tr><td style="padding:16px 0 0 0;border-top:1px solid #f1ebe3;font-size:11.5px;color:#9a9199;line-height:1.75;">
      数据来自 GoatCounter 前端埋点（无 Cookie）：只统计执行了 JS 的浏览器访问，不含 RSS 阅读器、爬虫与接口请求；广告拦截会造成少量漏计。<br>
      GoatCounter 不保存 IP 与设备型号；「地区」来自 IP 归属地推断，「设备」为系统 · 浏览器 · 屏幕宽度。<br>
      每天北京时间 00:17 后自动发送；当天 0 访问也会发一封。
    </td></tr>
  </table>
  </td></tr>
</table>
</body>
</html>
"""


# ------------------------------------------------------------------ 拉数（GoatCounter 导出 API）

def _site_code() -> str:
    """规范化站点代码：容忍填成完整网址 / 带 .goatcounter.com / 带空格。"""
    s = os.environ.get("GOATCOUNTER_SITE", "").strip()
    s = re.sub(r"^https?://", "", s, flags=re.I).strip("/")
    s = s.split("/")[0]
    if s.lower().endswith(".goatcounter.com"):
        s = s[:-len(".goatcounter.com")]
    return s


def _api(method: str, path: str, body: dict | None = None) -> tuple[int, bytes, dict]:
    site = _site_code()
    token = os.environ["GOATCOUNTER_TOKEN"].strip()
    url = f"https://{site}.goatcounter.com/api/v0/{path.lstrip('/')}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "visit-report/2.0",
    })
    try:
        with urllib.request.urlopen(req, timeout=90) as f:
            return f.status, f.read(), dict(f.headers)
    except urllib.error.HTTPError as e:
        raw = b""
        try:
            raw = e.read()
        except Exception:
            pass
        msg = raw.decode("utf-8", "replace")[:300]
        if e.code == 403:
            raise RuntimeError(
                "GoatCounter 拒绝了导出请求（403）：请到后台 API 页面编辑 visit-report token，"
                "勾上 Export 权限（或重建一个带 Export 的 token 更新 GitHub Secret GOATCOUNTER_TOKEN）；"
                "并确认 Settings → Data collection 已勾选 Individual pageviews。"
                f" 响应：{msg}") from None
        if e.code == 429:
            raise RuntimeError(
                "GoatCounter 导出接口限流（429，每小时只能导出一次），稍后再试即可。"
                f" 响应：{msg}") from None
        raise RuntimeError(f"GoatCounter API {e.code}（{method} {url}）：{msg}") from None


def _download_export(site: str, token: str, export_id: int) -> bytes:
    """轮询导出任务直到完成，再下载 gzip CSV。"""
    for _ in range(60):
        _status, body, _ = _api("GET", f"export/{export_id}")
        info = json.loads(body.decode("utf-8") or "{}")
        if info.get("error"):
            raise RuntimeError(f"GoatCounter 导出失败：{info['error']}")
        if info.get("finished_at"):
            break
        time.sleep(2)
    else:
        raise RuntimeError("GoatCounter 导出超时（2 分钟还没生成完）")

    # 下载（可能因刚落盘短暂 202，重试几次）
    for _ in range(10):
        url = f"https://{site}.goatcounter.com/api/v0/export/{export_id}/download"
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "visit-report/2.0",
        })
        try:
            with urllib.request.urlopen(req, timeout=120) as f:
                raw = f.read()
            return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
        except urllib.error.HTTPError as e:
            if e.code == 202:
                time.sleep(2)
                continue
            raise RuntimeError(f"下载导出文件失败（{e.code}）：{e.read()[:200]!r}") from None
    raise RuntimeError("下载导出文件超时")


def _parse_rows(csv_bytes: bytes) -> list[dict]:
    if csv_bytes[:2] == b"\x1f\x8b":
        csv_bytes = gzip.decompress(csv_bytes)
    text = csv_bytes.decode("utf-8", "replace").lstrip("\ufeff")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    if not rows:
        return []
    header = rows[0]
    # 首列可能带版本号前缀，如 "2Path"
    header = [re.sub(r"^\d+Path$", "Path", h) for h in header]
    idx = {h: i for i, h in enumerate(header)}
    need = ["Path", "Title", "Event", "Browser", "System", "Session", "Referrer",
            "Referrer scheme", "Screen size", "Location", "FirstVisit", "Date"]
    if any(k not in idx for k in need):
        raise RuntimeError(f"导出 CSV 表头不符合预期：{header}")
    out = []
    for r in rows[1:]:
        if len(r) < len(header):
            continue
        g = lambda k: r[idx[k]]
        dt = _parse_dt(g("Date"))
        if dt is None:
            continue
        out.append({
            "dt": dt,
            "path": g("Path") or "/",
            "title": g("Title") or "",
            "event": g("Event") or "",
            "browser": g("Browser") or "",
            "system": g("System") or "",
            "session": g("Session") or "",
            "ref": g("Referrer") or "",
            "ref_scheme": g("Referrer scheme") or "",
            "size": g("Screen size") or "",
            "location": g("Location") or "",
            "first": g("FirstVisit") or "",
        })
    return out


def _summarize(all_rows: list[dict], day: str, day_prev: str) -> dict:
    rows = [r for r in all_rows if r["dt"].date().isoformat() == day]
    prev_rows = [r for r in all_rows if r["dt"].date().isoformat() == day_prev]

    def norm_path(p: str) -> str:
        p = p or "/"
        if not p.startswith("/"):
            p = "/" + p
        # 去掉查询串与锚点，归并同一页
        return p.split("#", 1)[0].split("?", 1)[0]

    def uv_of(rs: list[dict]) -> int:
        return len({(r["session"] or f"anon-{i}") for i, r in enumerate(rs)})

    pages_map: dict[str, dict] = {}
    col_map = {name: 0 for name, _ in COLUMNS}
    ref_map: dict[str, int] = {}
    dev_kind_map: dict[str, int] = {}
    visits = []
    visits_sorted = sorted(rows, key=lambda r: r["dt"])

    for i, r in enumerate(visits_sorted):
        path = norm_path(r["path"])
        tit = friendly_title(path, r["title"])
        pg = pages_map.setdefault(path, {"path": path, "title": tit, "pv": 0, "sessions": set()})
        pg["pv"] += 1
        pg["sessions"].add(r["session"] or f"anon-{i}")
        col_map[classify(path)] += 1
        rn = ref_display(r["ref"], r["ref_scheme"])
        ref_map[rn] = ref_map.get(rn, 0) + 1
        kind = device_kind(r["system"], r["size"])
        dev_kind_map[kind] = dev_kind_map.get(kind, 0) + 1

    pages = sorted(
        [{"path": v["path"], "title": v["title"], "pv": v["pv"], "uv": len(v["sessions"])}
         for v in pages_map.values()],
        key=lambda x: (-x["pv"], x["path"]))[:10]

    # 最近访问（按时间倒序）
    for r in reversed(visits_sorted[-MAX_VISITS:]):
        path = norm_path(r["path"])
        first = str(r["first"]).strip().lower() in ("t", "true", "1", "yes")
        visits.append({
            "time": r["dt"].strftime("%H:%M"),
            "path": path,
            "title": friendly_title(path, r["title"]),
            "ref": ref_display(r["ref"], r["ref_scheme"]),
            "location": location_display(r["location"]),
            "device": device_label(r["system"], r["browser"], r["size"]),
            "new": first,
        })

    refs = [{"name": k, "pv": v} for k, v in
            sorted(ref_map.items(), key=lambda kv: (-kv[1], kv[0]))][:8]
    if len(ref_map) > 8:
        top_names = {r["name"] for r in refs}
        rest = sum(v for k, v in ref_map.items() if k not in top_names)
        if rest:
            refs[-1] = {"name": "其他来源", "pv": refs[-1]["pv"] + rest}
            refs = sorted(refs, key=lambda x: (-x["pv"], x["name"]))[:8]

    devices = {k: dev_kind_map.get(k, 0) for k in ("手机", "桌面", "平板") if dev_kind_map.get(k)}
    if dev_kind_map.get("未知"):
        devices["未知"] = dev_kind_map["未知"]

    # 最近不同设备（近 RECENT_DAYS 天，含报告日当天）：
    # 按「系统 + 浏览器 + 屏宽 + 地区」去重，每台设备只取最近一次访问。
    # 用当天全部 rows 算，不受「最近访客明细」只截最近 MAX_VISITS 条的影响
    # （同一台设备连续刷几十页会占满明细，其它设备就被挤掉了）。
    day_d = datetime.strptime(day, "%Y-%m-%d").date()
    dev_hist: dict[tuple, dict] = {}
    for r in all_rows:
        rd = r["dt"].date()
        if rd > day_d or (day_d - rd).days >= RECENT_DAYS:
            continue
        w = (r["size"] or "").split(",")[0].strip()
        key = ((r["system"] or "").strip().lower(),
               (r["browser"] or "").strip().lower(), w,
               (r["location"] or "").strip().lower())
        e = dev_hist.get(key)
        if e is None:
            e = dev_hist[key] = {"pv": 0, "last": None, "row": None}
        e["pv"] += 1
        if e["last"] is None or r["dt"] >= e["last"]:
            e["last"] = r["dt"]
            e["row"] = r
    recent_devices = []
    for e in sorted(dev_hist.values(), key=lambda x: x["last"], reverse=True)[:MAX_DEVICES]:
        r = e["row"]
        p = norm_path(r["path"])
        same_day = e["last"].date() == day_d
        recent_devices.append({
            "time": e["last"].strftime("%H:%M") if same_day else e["last"].strftime("%m-%d %H:%M"),
            "device": device_label(r["system"], r["browser"], r["size"]),
            "location": location_display(r["location"]),
            "ref": ref_display(r["ref"], r["ref_scheme"]),
            "title": friendly_title(p, r["title"]),
            "path": p,
            "col": classify(p),
            "pv": e["pv"],
        })

    return {
        "date": day,
        "pv": len(rows),
        "uv": uv_of(rows),
        "pv_prev": len(prev_rows),
        "uv_prev": uv_of(prev_rows),
        "pages": pages,
        "columns": col_map,
        "refs": refs,
        "devices": devices,
        "visits": visits,
        "recent_devices": recent_devices,
        "recent_devices_total": len(dev_hist),
        "visit_total": len(rows),
        "stats_note": "",
    }


def fetch_day(day: str) -> dict:
    site = _site_code()
    token = os.environ["GOATCOUNTER_TOKEN"].strip()
    print(f"  请求 GoatCounter 导出（站点 {site}）…")
    status, body, _ = _api("POST", "export", {"format": "csv"})
    info = json.loads(body.decode("utf-8") or "{}")
    eid = info.get("id")
    if not eid:
        raise RuntimeError(f"创建导出任务失败：HTTP {status} {body[:200]!r}")
    print(f"  导出任务 #{eid} 已创建，等待生成…")
    csv_bytes = _download_export(site, token, int(eid))
    all_rows = _parse_rows(csv_bytes)
    print(f"  导出共 {len(all_rows)} 条访问记录")
    day_prev = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    return _summarize(all_rows, day, day_prev)


# ------------------------------------------------------------------ 状态与发信

def load_state() -> dict:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("sent"), dict):
            return d
    except Exception:
        pass
    return {"sent": {}}


def mark_sent(day: str) -> None:
    st = load_state()
    st["sent"][day] = datetime.now(BJ).isoformat(timespec="seconds")
    # 只留最近 90 天，别让文件无限长
    cutoff = (datetime.now(BJ) - timedelta(days=90)).strftime("%Y-%m-%d")
    st["sent"] = {k: v for k, v in st["sent"].items() if k >= cutoff}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


DEFAULT_MAIL_TO = "rizzot@163.com,zhangzheng6@cmbc.com.cn"


def recipients(raw: str | None = None) -> list[str]:
    """解析收件人列表：逗号 / 分号 / 空白分隔，去空去重并保持顺序。"""
    raw = os.environ.get("MAIL_TO", DEFAULT_MAIL_TO) if raw is None else raw
    out: list[str] = []
    for part in re.split(r"[,;\s]+", raw or ""):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out or [DEFAULT_MAIL_TO.split(",", 1)[0]]


def build_message(d: dict, subject: str, banner: str = "") -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("MAIL_FROM", "rizzot@163.com")
    msg["To"] = ", ".join(recipients())
    msg.set_content(render_text(d))
    msg.add_alternative(render_html(d, banner=banner), subtype="html")
    return msg


def send_mail(msg: EmailMessage) -> None:
    host = os.environ.get("SMTP_HOST", "smtp.163.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    user = os.environ.get("MAIL_FROM", "rizzot@163.com")
    pwd = os.environ["MAIL_PASS"]
    with smtplib.SMTP_SSL(host, port, timeout=40) as s:
        s.login(user, pwd)
        s.send_message(msg)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="不联网、不发信；写样例到 .workbuddy/tmp")
    ap.add_argument("--input", help="dry-run 时用这份 JSON 做数据")
    ap.add_argument("--date", help="统计哪一天，默认北京昨天")
    ap.add_argument("--send", action="store_true", help="真发（拉数 + 发信 + 记录已发送）")
    ap.add_argument("--test", action="store_true", help="发测试邮件：拉数 + 发信，但不记已发送")
    ap.add_argument("--force", action="store_true", help="该日期已发送过也重发")
    args = ap.parse_args()

    day = args.date or (datetime.now(BJ) - timedelta(days=1)).strftime("%Y-%m-%d")

    if args.dry_run:
        if args.input:
            d = json.loads(Path(args.input).read_text(encoding="utf-8"))
        else:
            d = json.loads(json.dumps(SAMPLE_DATA))
            d["date"] = day
        html_s = render_html(d, banner="样例邮件 · 预览用：以下数字为示例数据，用来确认版式与字段；接入 GoatCounter 后每日发真实数据。")
        txt_s = render_text(d)
        TMP.mkdir(parents=True, exist_ok=True)
        hp = TMP / "visit-report-sample.html"
        tp = TMP / "visit-report-sample.txt"
        hp.write_text(html_s, encoding="utf-8")
        tp.write_text(txt_s, encoding="utf-8")
        dt = datetime.strptime(d["date"], "%Y-%m-%d")
        subject = (f"一球不落 · {dt.month} 月 {dt.day} 日访问日报："
                   f"{d['pv']} 次浏览 · {d['uv']} 位访客")
        print(f"[dry-run] 样例邮件已写入：\n  {hp}\n  {tp}")
        print(f"  建议主题：{subject}")
        return 0

    st = load_state()
    if not args.force and not args.test and day in st["sent"]:
        print(f"[跳过] {day} 的访问日报已在 {st['sent'][day]} 发送过。")
        return 0

    try:
        d = fetch_day(day)
    except RuntimeError as e:
        print(f"[失败] {e}")
        return 1

    dt = datetime.strptime(day, "%Y-%m-%d")
    subject = (f"一球不落 · {dt.month} 月 {dt.day} 日访问日报："
               f"{d['pv']} 次浏览 · {d['uv']} 位访客")
    banner = ""
    if args.test:
        subject = "【测试】" + subject
        banner = (f"测试邮件 · 数据为真实拉取（{day}，实时截至发送时刻）；"
                  f"正式日报会在每天北京时间 00:17 后自动发送前一天的数据。")
    msg = build_message(d, subject, banner=banner)

    if args.send or args.test:
        try:
            send_mail(msg)
        except Exception as e:
            print(f"[失败] 发送邮件出错：{type(e).__name__}: {e}")
            return 1
        if args.test:
            print(f"[测试已发送] {subject}")
        else:
            mark_sent(day)
            print(f"[已发送] {subject}")
    else:
        print(f"[渲染完成，未发送] {subject}（加 --send 或 --test 才真发）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
