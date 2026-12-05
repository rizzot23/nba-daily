# -*- coding: utf-8 -*-
"""03 字标调整：黑色汉字 + 01 的小悬球收尾，无英文（仅看效果，不动网站）"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = "#FAF7F2"
INK = "#211C18"        # 墨黑，略暖，贴在纸色上不刺眼
ORANGE = "#E08A4E"
SHADOW = "#F0C4A2"     # 影子，比 01 原稿深一档，小尺寸才看得见
MUTED = "#8A7E76"
LINE = "#E6DED6"
FONT = "C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/fonts/SmileySans-Oblique.ttf"
OUT = Path("C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/_build")

CHARS = ["球", "不", "落"]
TRACK = -0.06


def draw_wordmark(d, x, ybase, size, variant, ball_d=0.23, gap_after=0.16):
    """(x, ybase) 基线起笔。ball_d = 球直径 / 字号。返回右端 x"""
    f = ImageFont.truetype(FONT, size)
    cx = x
    for i, c in enumerate(CHARS):
        d.text((cx, ybase), c, font=f, fill=INK, anchor="ls")
        cx += d.textlength(c, font=f) + TRACK * size

    r = ball_d * size / 2
    bx = cx + gap_after * size + r
    cap = size * 0.72
    sw, sh = r * 2 * 0.62, r * 2 * 0.22
    sg = r * 2 * 0.14

    if variant == "A":      # 球心对齐字心，影子踩在基线上（悬得高，间距大）
        ball_cy = ybase - cap * 0.5
        shadow_bot = ybase
    elif variant == "B":    # 球贴着影子低悬（间距小，球快落地了）
        shadow_bot = ybase
        ball_cy = shadow_bot - sh - sg - r
    else:                   # C：无影子
        ball_cy = ybase - cap * 0.44
        shadow_bot = None

    d.ellipse((bx - r, ball_cy - r, bx + r, ball_cy + r), fill=ORANGE)
    if shadow_bot is not None:
        d.ellipse((bx - sw / 2, shadow_bot - sh, bx + sw / 2, shadow_bot), fill=SHADOW)
    return bx + r


W, H = 1280, 1310
im = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(im)
f_tag = ImageFont.truetype(FONT, 19)
f_en = ImageFont.truetype(FONT, 14)
f_cap = ImageFont.truetype(FONT, 13)

LEFT = 76
BIG = 150
ASC, DESC = ImageFont.truetype(FONT, BIG).getmetrics()
BLOCK = ASC + DESC * 0.6     # 一行字标的实际占高

rows = [
    ("A", "球心对齐字心，影子踩在基线上", "球悬得高，间距拉开"),
    ("B", "球贴着影子低悬", "球快落地了，收得更紧"),
    ("C", "不要影子，只留一颗实心球", "对照：接近原来那颗句点"),
]
y = 78
for v, t1, t2 in rows:
    d.text((LEFT, y), f"{v}  {t1}", font=f_tag, fill=ORANGE, anchor="lm")
    d.text((LEFT + d.textlength(f"{v}  {t1}", font=f_tag) + 14, y), t2,
           font=f_en, fill=MUTED, anchor="lm")
    draw_wordmark(d, LEFT + 6, y + 40 + ASC, BIG, v)
    y += 40 + BLOCK + 58

# ---------------- 右栏：只放大收尾那颗球 ----------------
RX = 800
d.text((RX, 78), "收尾那颗球 · 放大", font=f_tag, fill=ORANGE, anchor="lm")
d.text((RX + d.textlength("收尾那颗球 · 放大", font=f_tag) + 14, 78),
       "连同最后一个字的右侧一角", font=f_en, fill=MUTED, anchor="lm")

FB = 78
ASCB = ImageFont.truetype(FONT, FB).getmetrics()[0]
for i, v in enumerate(("A", "B")):
    top = 120 + i * 250
    d.text((RX, top), f"{v} 态", font=f_cap, fill=MUTED, anchor="lm")
    d.rounded_rectangle((RX, top + 16, RX + 320, top + 186), radius=14,
                        fill="#FCF9F5", outline=LINE, width=2)
    ybase = top + 16 + 150
    d.text((RX + 34, ybase), "落", font=ImageFont.truetype(FONT, FB), fill=INK, anchor="ls")
    d.line((RX + 28, ybase, RX + 292, ybase), fill="#EAD9C9", width=1)
    xr = RX + 34 + d.textlength("落", font=ImageFont.truetype(FONT, FB))
    r = FB * 0.23 / 2
    bx = xr + FB * 0.16 + r
    if v == "A":
        ball_cy = ybase - FB * 0.72 * 0.5
        shadow_bot = ybase
    else:
        shadow_bot = ybase
        ball_cy = shadow_bot - r * 2 * 0.22 - r * 2 * 0.14 - r
    d.ellipse((bx - r, ball_cy - r, bx + r, ball_cy + r), fill=ORANGE)
    d.ellipse((bx - r * 0.62, shadow_bot - r * 2 * 0.22,
               bx + r * 0.62, shadow_bot), fill=SHADOW)

# ---------------- 缩小检验 ----------------
SEC = y + 6
d.line((LEFT, SEC, W - LEFT, SEC), fill=LINE, width=2)
d.text((LEFT, SEC + 34), "缩小检验", font=f_tag, fill=ORANGE, anchor="lm")
d.text((LEFT + d.textlength("缩小检验", font=f_tag) + 14, SEC + 34),
       "网站顶栏实际字高，影子还看不看得见", font=f_en, fill=MUTED, anchor="lm")

yy = SEC + 74
d.text((150, yy), "A · 带影子", font=f_cap, fill=MUTED, anchor="lm")
d.text((600, yy), "C · 无影子", font=f_cap, fill=MUTED, anchor="lm")
yy += 44
for size in (44, 30, 22):
    asc = ImageFont.truetype(FONT, size).getmetrics()[0]
    d.text((LEFT, yy), f"{size}px", font=f_en, fill=MUTED, anchor="lm")
    draw_wordmark(d, 150, yy + asc * 0.62, size, "A")
    draw_wordmark(d, 600, yy + asc * 0.62, size, "C")
    yy += 96

d.line((LEFT, H - 52, W - LEFT, H - 52), fill=LINE, width=2)
d.text((LEFT, H - 30), "预览图，未改动网站任何文件。字形沿用现有字体，成品会转曲重做。",
       font=f_en, fill=MUTED, anchor="lm")

im.save(OUT / "wordmark-03-preview.png")
print("ok", im.size, "block", round(BLOCK))
