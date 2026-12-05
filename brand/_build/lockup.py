# -*- coding: utf-8 -*-
"""三个方向放进网站顶栏的组合态预览（不是成品，只为看出上站效果）"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1320, 700
BG = "#FAF7F2"
ORANGE = "#E08A4E"
DEEP = "#3A2E28"
MUTED = "#8A7E76"
FONT = "C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/fonts/SmileySans-Oblique.ttf"
OUT = Path("C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/_build")

im = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(im)

f_cn = ImageFont.truetype(FONT, 44)
f_en = ImageFont.truetype(FONT, 15)
f_note = ImageFont.truetype(FONT, 20)

def spaced(draw, xy, text, font, fill, gap):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill, anchor="lm")
        x += draw.textlength(ch, font=font) + gap
    return x

rows = [
    ("dir-01", "01  悬球 · 纯符号", True),
    ("dir-02", "02  Q · 字母标", True),
    ("dir-03", "03  球不落 · 文字标", False),   # 标记本身就是字，右边不再重复中文名
]
y0 = 90
for i, (name, note, with_cn) in enumerate(rows):
    cy = y0 + i * 185
    mark = Image.open(OUT / f"{name}.png").convert("RGB")
    # 裁掉纸色边，只留图形本体再缩放，免得在 header 里看起来很小
    px = mark.convert("L")
    box = px.point(lambda v: 0 if v > 246 else 255).getbbox()
    if box:
        mark = mark.crop(box)
    mh = 96 if with_cn else 74
    mw = int(mark.width * mh / mark.height)
    if mw > (240 if with_cn else 200):
        mw = 240 if with_cn else 200
        mh = int(mark.height * mw / mark.width)
    mark = mark.resize((mw, mh), Image.LANCZOS)
    im.paste(mark, (72, cy - mh // 2))

    tx = 72 + mw + 30
    if with_cn:
        d.text((tx, cy - 14), "一球不落", font=f_cn, fill=DEEP, anchor="lm")
        spaced(d, (tx + 2, cy + 26), "EVERY BALL COUNTS", f_en, MUTED, 2)
    else:
        spaced(d, (tx + 2, cy + 2), "EVERY BALL COUNTS", f_en, MUTED, 2)

    d.text((W - 60, cy), note, font=f_note, fill=MUTED, anchor="rm")

d.line((60, H - 46, W - 60, H - 46), fill="#E6DED6", width=2)
d.text((72, H - 26), "组合态：标记 + 中文名 + 英文副标（示意，成品会比这里精细）",
       font=f_note, fill=MUTED, anchor="lm")

im.save(OUT / "lockup-preview.png")
print("ok", im.size)
