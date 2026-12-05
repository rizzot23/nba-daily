#!/usr/bin/env python3
"""抓取单篇新闻正文 → 本地纯文本素材，供留洋人工录入时逐字核对。

为什么需要它
------------
虎扑/腾讯这类帖子页的正文就在 HTML 里，但直接在会话里读网页会被摘要、被截断，
人工录入时「12 分 3 板 7 助」这种数字容易看错一位。抓成本地纯文本后可以逐字比对，
原始 HTML 也留一份，来源可追溯。

它**不能**做的：自己发现「今天有什么」。GitHub Actions 里没有网页搜索能力，
虎扑的搜索页/列表页是前端渲染（HTML 里没有结果文本），公众号正文在非微信环境
只有校验壳页。所以流程仍是：人搜到链接 → 本脚本抓正文 → 人取事实录 manual_games。

用法
----
    python scripts/fetch_news.py <url> [<url> ...]
    python scripts/fetch_news.py --from links.txt        # 一行一个链接
    python scripts/fetch_news.py <url> --raw             # 同时留原始 HTML

产物：.workbuddy/raw/<北京日期>-<站点>-<标题片段>.txt（及同名 .html）
"""

from __future__ import annotations

import argparse
import html as htmllib
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTDIR = ROOT / ".workbuddy" / "raw"
BJ = timezone(timedelta(hours=8))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# 站点样板行：导航、登录、下载 App、版权尾巴，留着只会干扰读数
NOISE = re.compile(
    r"^(登录|注册|下载|打开|安装|分享|收藏|评论|举报|返回|首页|上一页|下一页|"
    r"版权所有|Copyright|免责声明|相关阅读|热门推荐|广告|扫码|微信扫一扫)")

WECHAT_HINT = ("公众号链接在非微信环境只能拿到校验壳页（实测 200 但正文为空），"
               "抓不到是正常的。改用虎扑/腾讯/网易的转载或短讯链接。")


def _decode(raw: bytes, content_type: str) -> str:
    """中文站常是 GBK。先按 header 里的 charset，再按 utf-8 strict，最后 gbk。"""
    enc = ""
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    if m:
        enc = m.group(1).lower()
    for cand in ([enc] if enc else []) + ["utf-8", "gb18030"]:
        try:
            return raw.decode(cand)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def _title_of(h: str) -> str:
    for pat in (r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
                r"<title[^>]*>(.*?)</title>"):
        m = re.search(pat, h, re.I | re.S)
        if m:
            t = htmllib.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
            if t:
                t = re.sub(r"\s+", " ", t)
                # 站点尾巴不要：「…-虎扑社区」「…_腾讯新闻」
                t = re.sub(r"\s*[-_|]\s*(虎扑社区|虎扑|腾讯新闻|网易|新浪体育|"
                           r"雷速体育|直播吧|手机新浪网)\s*$", "", t)
                return t
    return ""


def _text_of(h: str) -> str:
    """无依赖的正文提取：剥脚本样式 → 标签转换行 → 逐行清洗 → 去样板/去重。

    不追求完美，只要把「谁得了几分、打了几分钟」这些事实留在文本里。
    """
    h = re.sub(r"(?is)<(script|style|noscript|svg|iframe)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?is)<!--.*?-->", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|section|article)>", "\n", h)
    h = re.sub(r"(?s)<[^>]+>", "\n", h)
    h = htmllib.unescape(h)

    out: list[str] = []
    seen: set[str] = set()
    for ln in h.splitlines():
        ln = re.sub(r"[ \t\u3000]+", " ", ln).strip()
        if len(ln) < 8 or NOISE.match(ln):
            continue
        if re.fullmatch(r"[\d\s:：/\-—.,%()]+", ln):        # 纯数字行（比分条之类没用）
            continue
        if ln in seen:                                       # 重复的导航/推荐
            continue
        seen.add(ln)
        out.append(ln)
    return "\n".join(out)


def _safe(name: str, limit: int = 24) -> str:
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "", name).strip()
    name = re.sub(r"\s+", "-", name)
    return name[:limit] or "untitled"


def fetch(url: str, keep_raw: bool = False) -> Path | None:
    is_wechat = "mp.weixin.qq.com" in url
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status = r.status
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        print(f"  ✗ HTTP {e.code}：{url}")
        return None
    except Exception as e:                                   # 超时 / DNS / 代理
        print(f"  ✗ {type(e).__name__}：{e}（{url}）")
        return None

    page = _decode(raw, ctype)
    title = _title_of(page) or url
    body = _text_of(page)

    if len(body) < 400 and is_wechat:
        print(f"  ✗ 公众号只拿到校验壳页（{len(body)} 字符）。{WECHAT_HINT}")
        return None
    if len(body) < 200:
        print(f"  ✗ 正文过短（{len(body)} 字符，HTTP {status}），可能被反爬或页面是前端渲染")
        return None

    host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
    stamp = datetime.now(BJ).strftime("%Y-%m-%d")
    OUTDIR.mkdir(parents=True, exist_ok=True)
    base = f"{stamp}-{_safe(host, 20)}-{_safe(title)}"
    txt = OUTDIR / f"{base}.txt"
    txt.write_text(f"{title}\n{url}\n抓取时间：{datetime.now(BJ):%Y-%m-%d %H:%M}\n"
                   f"{'-' * 60}\n{body}\n", encoding="utf-8")
    if keep_raw:
        (OUTDIR / f"{base}.html").write_text(page, encoding="utf-8")

    print(f"  ✓ {len(body)} 字符 → {txt.relative_to(ROOT)}")
    print(f"    标题：{title[:60]}")
    return txt


def main() -> int:
    ap = argparse.ArgumentParser(description="抓单篇新闻正文，存成本地素材")
    ap.add_argument("urls", nargs="*", help="一个或多个链接")
    ap.add_argument("--from", dest="from_file", help="从文件读链接（一行一个）")
    ap.add_argument("--raw", action="store_true", help="同时保留原始 HTML")
    args = ap.parse_args()

    urls = list(args.urls)
    if args.from_file:
        p = Path(args.from_file)
        if not p.exists():
            print(f"找不到 {p}", file=sys.stderr)
            return 2
        urls += [x.strip() for x in p.read_text(encoding="utf-8").splitlines()
                 if x.strip() and not x.strip().startswith("#")]
    if not urls:
        ap.print_help()
        return 2

    ok = 0
    for u in urls:
        print(f"· {u}")
        if fetch(u, args.raw):
            ok += 1

    print(f"\n完成 {ok}/{len(urls)} 篇，存在 {OUTDIR.relative_to(ROOT)}")
    if ok < len(urls):
        print("抓不到的：换成虎扑/腾讯/网易的短讯链接再试；公众号在非微信环境抓不了。")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
