# -*- coding: utf-8 -*-
"""网站图标：方形 → 圆形（2026-12-05 用户要求）

只改外形，不动字：仍是「一球不落」四字 2×2、皮棕底、墨色得意黑。
输出：
  brand/icon-round.png        512 RGBA，四角透明，主源
  docs/assets/favicon.png     同上，浏览器标签页用
  docs/assets/favicon.ico     真 ICO（16/32/48 多尺寸）
  apple-touch-icon / avatar   保持不透明方形 —— iOS 自己切圆角，
                              透明区会被填成黑色，og:image 也不吃透明
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BRAND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BRAND))
import wordmark_name as W  # noqa: E402  复用同一套字形/字距/裁边

OUT = Path(__file__).resolve().parent
LEATHER = W.LEATHER
PAPER = (250, 249, 246)


def art(inset, canvas=1024, ss=2):
    """皮棕圆盘 + 居中的 2×2 四字，返回 RGBA 圆图"""
    txt = W.stacked(["一球", "不落"], W.SZ, W.TRACK, int(W.SZ * 0.10), W.INK)
    big = canvas * ss
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([0, 0, big - 1, big - 1], fill=LEATHER + (255,))

    inner = big * (1 - inset * 2)
    r = min(inner / txt.width, inner / txt.height)
    t = txt.resize((max(1, int(txt.width * r)), max(1, int(txt.height * r))), Image.LANCZOS)
    im.alpha_composite(t, ((big - t.width) // 2, (big - t.height) // 2))
    return im.resize((canvas, canvas), Image.LANCZOS)


def preview():
    Wd, Hd = 1120, 720
    sheet = Image.new("RGB", (Wd, Hd), PAPER)
    d = ImageDraw.Draw(sheet)
    cn = ImageFont.truetype(W.LABEL, 21)
    cap = ImageFont.truetype(W.LABEL, 13)
    sml = ImageFont.truetype(W.LABEL, 12)
    ttl = ImageFont.truetype(W.LABEL, 14)

    d.text((44, 28), "网站图标 · 方形改圆", font=cn, fill=(30, 28, 32))
    d.text((44, 60), "字一个没动：四字 2×2、皮棕 #D9925A、墨色得意黑。只把画布从方块改成圆盘，四角透明。",
           font=sml, fill=(110, 106, 102))

    new_icon = art(0.17)
    old_icon = Image.open(BRAND / "avatar-square.png").convert("RGBA")

    # A 主图对照
    d.text((44, 104), "A  新旧对照（等比）", font=ttl, fill=(30, 28, 32))
    for i, (img, note) in enumerate(((old_icon, "旧 · 方形（标签页里是个色块）"),
                                     (new_icon, "新 · 圆形（与字标末尾那颗球同形）"))):
        x = 44 + i * 230
        box = img.resize((190, 190), Image.LANCZOS)
        sheet.paste(box, (x, 136), box)
        d.text((x, 340), note, font=cap, fill=(110, 106, 102))

    # B 标签栏实尺寸
    bx = 540
    d.text((bx, 104), "B  标签栏实尺寸", font=ttl, fill=(30, 28, 32))
    rows = [(136, (228, 228, 228), (250, 250, 250), (58, 56, 54), "浅色标签"),
            (206, (54, 54, 56), (76, 76, 78), (236, 236, 236), "深色标签")]
    for y, bar, tab, fg, note in rows:
        d.rounded_rectangle([bx, y, bx + 540, y + 54], radius=9, fill=bar)
        d.rounded_rectangle([bx, y, bx + 250, y + 54], radius=9, fill=tab)
        ic = new_icon.resize((16, 16), Image.LANCZOS)
        sheet.paste(ic, (bx + 14, y + 19), ic)
        d.text((bx + 40, y + 17), "一球不落 · Zyz", font=cap, fill=fg)
        d.text((bx + 300, y + 19), note, font=sml, fill=(150, 146, 140) if bar[0] > 128 else (170, 170, 170))

    # C 逐级缩小
    d.text((44, 396), "C  逐级缩小", font=ttl, fill=(30, 28, 32))
    xx = 44
    for sz in (128, 64, 48, 32, 16):
        ic = new_icon.resize((sz, sz), Image.LANCZOS)
        sheet.paste(ic, (xx, 428 + (128 - sz)), ic)
        d.text((xx, 566), f"{sz}px", font=cap, fill=(110, 106, 102))
        xx += sz + 36

    # D 与字标同框（看是否同一套语言）
    d.text((540, 396), "D  与字标同框", font=ttl, fill=(30, 28, 32))
    mark = Image.open(BRAND / "wordmark-a.png")
    mh = 46
    mk = mark.resize((int(mark.width * mh / mark.height), mh), Image.LANCZOS)
    sheet.paste(mk, (540, 440), mk)
    ic32 = new_icon.resize((34, 34), Image.LANCZOS)
    sheet.paste(ic32, (540 + mk.width + 18, 440), ic32)

    d.text((44, 620), "16px 下四字必然糊成一团墨，这是 2×2 排布的物理下限，旧方形版同样如此，不是改圆造成的；"
                      "圆形因为面积少一圈，看起来会更轻一点。", font=sml, fill=(140, 132, 124))
    d.text((44, 646), "apple-touch-icon 与 og:image 仍用不透明方形：iOS 会自己切圆角，透明区在 iOS 上会渲染成黑色。",
           font=sml, fill=(140, 132, 124))
    out = OUT / "icon-round-preview.png"
    sheet.save(out, "PNG", optimize=True)
    return out


def main():
    master = art(0.17)
    (BRAND / "icon-round.png").write_bytes(b"")  # 占位，随后覆盖
    master.resize((512, 512), Image.LANCZOS).save(BRAND / "icon-round.png", "PNG", optimize=True)

    assets = BRAND.parent / "docs" / "assets"
    master.resize((512, 512), Image.LANCZOS).save(assets / "favicon.png", "PNG", optimize=True)

    # 真 ICO（多尺寸）。以前 docs/favicon.ico 是「PNG 改名」，浏览器凑合能用；
    # 这里给出真正的 16/32/48 三档，任务栏和书签栏都能挑到合适的一档。
    ico = BRAND / "favicon.ico"
    master.resize((48, 48), Image.LANCZOS).save(
        ico, "ICO", sizes=[(16, 16), (32, 32), (48, 48)])

    print(preview())
    for p in (BRAND / "icon-round.png", assets / "favicon.png", ico, OUT / "icon-round-preview.png"):
        im = Image.open(p)
        print(f"{p.name:26s} {p.stat().st_size // 1024:>3} KB  {im.size} {im.mode}")
    print("中线像素(应为皮棕):", master.getpixel((512, 40))[:3], " 角(应 alpha=0):", master.getpixel((3, 3)))


if __name__ == "__main__":
    main()
