# -*- coding: utf-8 -*-
"""把 A 排字标放进真正的顶栏里，1:1 看效果（不动网站）"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = "#FAF7F2"
INK = "#211C18"
ORANGE = "#E08A4E"
SHADOW = "#F0C4A2"
MUTED = "#6F6A74"
LINE = "#E6DED6"
FONT = "C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/fonts/SmileySans-Oblique.ttf"
OUT = Path("C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/_build")

CHARS = ["球", "不", "落"]
TRACK = -0.06


def wordmark(d, x, ybase, size, ball_d=0.23, gap_after=0.16, shadow=True):
    f = ImageFont.truetype(FONT, size)
    cx = x
    for c in CHARS:
        d.text((cx, ybase), c, font=f, fill=INK, anchor="ls")
        cx += d.textlength(c, font=f) + TRACK * size
    r = ball_d * size / 2
    bx = cx + gap_after * size + r
    cap = size * 0.72
    cy = ybase - cap * 0.5
    d.ellipse((bx - r, cy - r, bx + r, cy + r), fill=ORANGE)
    if shadow:
        sw, sh = r * 2 * 0.62, r * 2 * 0.22
        d.ellipse((bx - sw / 2, ybase - sh, bx + sw / 2, ybase), fill=SHADOW)
    return bx + r


W, H = 1200, 176
im = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(im)

# 顶栏：左字标、右五项导航（尺寸与线上一致）
SIZE = 22
asc = ImageFont.truetype(FONT, SIZE).getmetrics()[0]
ybase = 56 + SIZE * 0.36
end = wordmark(d, 48, ybase, SIZE)

f_nav = ImageFont.truetype(FONT, 15)
x = W - 48
for item in reversed(["首页", "战报", "英语", "文摘", "留洋"]):
    wtext = d.textlength(item, font=f_nav)
    d.text((x - wtext, 56), item, font=f_nav, fill=MUTED, anchor="lm")
    x -= wtext + 30

d.line((0, 132, W, 132), fill=LINE, width=2)
d.text((48, 154), "顶栏 1:1（字标 22px 高，球与影子按 A 排）", font=ImageFont.truetype(FONT, 11),
       fill=MUTED, anchor="lm")

im.save(OUT / "wordmark-03-header.png")
print("ok", im.size)

# 2 倍放大版，看细节
im2 = im.crop((0, 0, 420, 100)).resize((840, 200), Image.LANCZOS)
im2.save(OUT / "wordmark-03-header-2x.png")
print("ok2", im2.size)
