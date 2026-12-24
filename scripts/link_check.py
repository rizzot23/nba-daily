"""全站链接体检：从 sitemap.xml + 首页出发，把站内链接、图片、样式、脚本挨个请求一遍。

用法：
    python scripts/link_check.py                # 查线上（默认 https://nba.20120122.xyz）
    python scripts/link_check.py --local        # 查本地 docs/ 目录（离线，不请求网络）
    python scripts/link_check.py --base https://xxx/  # 查别的域名（比如预览站）

为什么要有这个脚本：站点的外壳（导航、页脚、订阅页）是模板统一生成的，一旦某个
相对路径写错，错误会同时出现在几十个页面上，而且只在下钻一层时才暴露。以前靠
手工 curl 抽查，容易漏；这里一次跑完全部页面，几秒钟出结果。
"""
from __future__ import annotations

import argparse
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
UA = {"User-Agent": "Mozilla/5.0 (link_check)"}


def fetch(url: str, timeout: int = 20) -> tuple[int, str, str]:
    """返回 (状态码, content-type, 正文)。"""
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype = r.headers.get("content-type", "")
            body = r.read() if "html" in ctype or "xml" in ctype else b""
            return r.status, ctype, body.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, "", ""
    except Exception as e:  # 握手失败、超时等
        return 0, type(e).__name__, ""


def extract(html: str, page_url: str) -> list[str]:
    """取出页面里所有需要能打开的地址（a href / img src / link href / script src）。

    先把 <script> / <style> 整段删掉：发布台那种页面会用 JS 拼 href（"a href=' + u + '"），
    照字面取出来是假坏链。
    """
    html = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", html, flags=re.I | re.S)
    out = []
    for m in re.finditer(r'<(a|img|link|script)\b[^>]*?(?:href|src)="([^"]*)"', html, re.I):
        raw = m.group(2).strip()
        if not raw or raw.startswith(("#", "mailto:", "javascript:", "data:")):
            continue
        out.append(urljoin(page_url, raw))
    return out


def local_check() -> int:
    """离线模式：按 docs/ 真实文件判断，路径解析规则与线上一致。"""
    pages = sorted(DOCS.rglob("*.html"))
    bad = []
    seen = set()
    for p in pages:
        rel = p.relative_to(DOCS).as_posix()
        fake = "https://site.invalid/" + rel
        for u in extract(p.read_text(encoding="utf-8", errors="replace"), fake):
            if not u.startswith("https://site.invalid/"):
                continue                      # 站外链接离线不查
            path = urlparse(u).path.lstrip("/")
            if u in seen:
                continue
            seen.add(u)
            target = DOCS / path
            if path == "" or path.endswith("/"):
                target = DOCS / path / "index.html"
            if not target.exists():
                bad.append((rel, u.replace("https://site.invalid/", "/"), "文件不存在"))
    print(f"离线检查 {len(pages)} 个页面、{len(seen)} 个站内地址")
    for src, target, why in bad:
        print(f"  坏链 {src} → {target}  ({why})")
    print("结果：" + ("全部可达" if not bad else f"{len(bad)} 个坏链"))
    return 1 if bad else 0


def online_check(base: str) -> int:
    base = base.rstrip("/") + "/"
    pages, queue, bodies = [], [base], {}
    while queue:                              # 先把 HTML 页面爬完（站内、同域）
        url = queue.pop(0)
        if url in pages:
            continue
        code, ctype, body = fetch(url)
        pages.append(url)
        if code != 200 or "html" not in ctype:
            continue
        bodies[url] = body
        for u in extract(body, url):
            if urlparse(u).netloc != urlparse(base).netloc:
                continue
            u = u.split("#")[0]
            if u not in pages and u not in queue:
                queue.append(u)

    targets = []                              # 再把所有资源地址汇总去重
    for url, body in bodies.items():
        targets.extend(extract(body, url))

    host = urlparse(base).netloc
    uniq = sorted({u.split("#")[0] for u in targets if urlparse(u).netloc == host})
    bad = []
    for u in uniq:
        code, why, _ = fetch(u)
        if code != 200:
            bad.append((u, code or why))
    print(f"线上检查 {len(pages)} 个页面、{len(uniq)} 个地址（{base}）")
    for u, why in bad:
        print(f"  坏链 {u}  ({why})")
    print("结果：" + ("全部 200" if not bad else f"{len(bad)} 个不可达"))
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="站内链接体检")
    ap.add_argument("--base", default="https://nba.20120122.xyz/")
    ap.add_argument("--local", action="store_true", help="离线检查本地 docs/")
    a = ap.parse_args()
    return local_check() if a.local else online_check(a.base)


if __name__ == "__main__":
    sys.exit(main())
