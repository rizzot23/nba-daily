# -*- coding: utf-8 -*-
"""A 方案定稿方向：黑字「球不落」+ 末尾悬球，球径放大一档（仅预览，不动网站）"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = "#FAF7F2"
INK = "#211C18"
ORANGE = "#E08A4E"
SHADOW = "#F0C4A2"
MUTED = "#8A7E76"
LINE = "#E6DED6"
FONT = "C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/fonts/SmileySans-Oblique.ttf"
OUT = Path("C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/_build")

CHARS = ["球", "不", "落"]
TRACK = -0.06


def wordmark(d, x, ybase, size, ball_d=0.27, gap_after=0.17, shadow=True):
    f = ImageFont.truetype(FONT, size)
    cx = x
    for c in CHARS:
        d.text((cx, ybase), c, font=f, fill=INK, anchor="ls")
        cx += d.textlength(c, font=f) + TRACK * size
    r = ball_d * size / 2
    bx = cx + gap_after * size + r
    cy = ybase - size * 0.72 * 0.5          # 球心对齐字心
    d.ellipse((bx - r, cy - r, bx + r, cy + r), fill=ORANGE)
    if shadow:                               # 影子踩在基线上
        sw, sh = r * 2 * 0.62, r * 2 * 0.22
        d.ellipse((bx - sw / 2, ybase - sh, bx + sw / 2, ybase), fill=SHADOW)
    return bx + r


W, H = 1280, 1010
im = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(im)
f_tag = ImageFont.truetype(FONT, 19)
f_en = ImageFont.truetype(FONT, 14)
f_cap = ImageFont.truetype(FONT, 13)

LEFT = 76

# ---- 主稿：A 排，球径 0.27 ----
d.text((LEFT, 76), "A 方案 · 球径放大后的定稿方向", font=f_tag, fill=ORANGE, anchor="lm")
d.text((LEFT + d.textlength("A 方案 · 球径放大后的定稿方向", font=f_tag) + 14, 76),
       "黑字 + 悬球，影子踩基线", font=f_en, fill=MUTED, anchor="lm")
BIG = 170
asc = ImageFont.truetype(FONT, BIG).getmetrics()[0]
wordmark(d, LEFT + 6, 138 + asc, BIG, 0.27)

# ---- 球径三档对比 ----
d.line((LEFT, 360, W - LEFT, 360), fill=LINE, width=2)
d.text((LEFT, 392), "球径三档", font=f_tag, fill=ORANGE, anchor="lm")
d.text((LEFT + d.textlength("球径三档", font=f_tag) + 14, 392),
       "同一字号下，球直径占字号的比例", font=f_en, fill=MUTED, anchor="lm")

y = 470
for ratio, note in ((0.23, "原稿 · 偏小"), (0.27, "加大一档（现在这版）"), (0.31, "再大一档 · 更抢眼")):
    asc = ImageFont.truetype(FONT, 96).getmetrics()[0]
    d.text((LEFT, y), f"{ratio:.2f}", font=f_en, fill=MUTED, anchor="lm")
    wordmark(d, 132, y + asc * 0.62, 96, ratio)
    d.text((430, y), note, font=f_cap, fill=MUTED, anchor="lm")
    y += 118

# ---- 顶栏 1:1 ----
SEC = 800
d.line((LEFT, SEC, W - LEFT, SEC), fill=LINE, width=2)
d.text((LEFT, SEC + 30), "顶栏 1:1", font=f_tag, fill=ORANGE, anchor="lm")
d.text((LEFT + d.textlength("顶栏 1:1", font=f_tag) + 14, SEC + 30),
       "22px 字高下能不能看见那颗球", font=f_en, fill=MUTED, anchor="lm")

f_nav = ImageFont.truetype(FONT, 15)
for i, ratio in enumerate((0.27, 0.31)):
    yy = SEC + 62 + i * 46
    asc2 = ImageFont.truetype(FONT, 22).getmetrics()[0]
    d.text((LEFT, yy), f"{ratio:.2f}", font=f_cap, fill=MUTED, anchor="lm")
    wordmark(d, 116, yy + asc2 * 0.62, 22, ratio)
    d.text((230, yy), f"球径 {int(round(22 * ratio))}px", font=f_cap, fill=MUTED, anchor="lm")
    x = W - 48
    for item in reversed(["首页", "战报", "英语", "文摘", "留洋"]):
        wt = d.textlength(item, font=f_nav)
        d.text((x - wt, yy), item, font=f_nav, fill=MUTED, anchor="lm")
        x -= wt + 30

d.text((W - 48, SEC + 30), "右边是现行导航，只为对比例", font=f_cap, fill=MUTED, anchor="rm")

im.save(OUT / "wordmark-03-a.png")
print("ok", im.size)
