# -*- coding: utf-8 -*-
"""一球不落 · LOGO 三个方向小稿（风格推荐轮，不是成品）

不是成品稿：只用来让用户看出三条路子在「构成 / 主体 / 图文主从」上的差别。
成品轮按选定方向做 1024/512、四态与验证。
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 4
W = 640
BG = "#FAF7F2"
ORANGE = "#E08A4E"
ORANGE_DEEP = "#A85A2A"
ORANGE_PALE = "#F2C8A6"   # 主色的浅调，只用于投影

FONT = "C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/fonts/SmileySans-Oblique.ttf"
OUT = Path("C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/_build")


def board():
    im = Image.new("RGB", (W * S, W * S), BG)
    return im, ImageDraw.Draw(im)


def save(im, name):
    im.resize((W, W), Image.LANCZOS).save(OUT / f"{name}.png")
    return name


# ---------------------------------------------------------------- 01 悬球
def d01():
    """球 + 一小片地面投影，中间留着缝 —— 球还没落地。"""
    im, d = board()
    u = W * S
    cx, cy = u * 0.5, u * 0.43
    r = u * 0.30
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ORANGE)
    ew, eh = u * 0.30, u * 0.042
    ey = cy + r + u * 0.085
    d.ellipse((cx - ew / 2, ey - eh / 2, cx + ew / 2, ey + eh / 2), fill=ORANGE_PALE)
    return save(im, "dir-01")


# ---------------------------------------------------------------- 02 Q
def d02():
    """粗环 + 右下缺口 + 短尾 = Q。尾巴短而粗、与环带连成一体，避免读成放大镜。"""
    im, d = board()
    u = W * S
    cx, cy = u * 0.5, u * 0.5
    R = u * 0.31
    ring = u * 0.075
    # 完整的环，尾巴从内壁穿过环带伸出外侧 —— 交叉才是字母 Q，
    # 接在环外就是放大镜的柄。
    d.ellipse((cx - R, cy - R, cx + R, cy + R), outline=ORANGE, width=int(ring))

    a = math.radians(44)
    ri = R - ring
    dx, dy = math.cos(a), math.sin(a)
    px, py = -dy, dx
    start, end = ri * 0.72, R + u * 0.062
    w0, w1 = ring * 0.48, ring * 0.40
    b0x, b0y = cx + dx * start, cy + dy * start
    b1x, b1y = cx + dx * end, cy + dy * end
    d.polygon([
        (b0x + px * w1, b0y + py * w1),
        (b1x + px * w0, b1y + py * w0),
        (b1x - px * w0, b1y - py * w0),
        (b0x - px * w1, b0y - py * w1),
    ], fill=ORANGE)
    return save(im, "dir-02")


# ---------------------------------------------------------------- 03 汉字
def d03():
    """「球」实心，「不落」画成空心 —— 球还在（实），落没发生（空）。

    推荐轮只为看版式；成品轮会把字形转曲重做，不直接摆字体。
    """
    im, d = board()
    u = W * S
    size = int(u * 0.245)
    f = ImageFont.truetype(FONT, size)
    chars = ["球", "不", "落"]
    track = -size * 0.06
    widths = [d.textlength(c, font=f) for c in chars]
    total = sum(widths) + track * (len(chars) - 1)
    x = (u - total) / 2
    y = u * 0.5
    for i, c in enumerate(chars):
        d.text((x, y), c, font=f, fill=ORANGE_DEEP, anchor="lm")
        x += widths[i] + track
    # 末尾一颗球：字标的句点换成一个实心圆，就是那颗还没落的球
    dot = size * 0.34
    d.ellipse((x + size * 0.10, y - dot / 2,
               x + size * 0.10 + dot, y + dot / 2), fill=ORANGE)
    return save(im, "dir-03")


# ---------------------------------------------------------------- 对比图
def sheet(names):
    gutter, label_h, pad = 40, 104, 48
    width = W * 3 + gutter * 2 + pad * 2
    height = W + label_h + pad * 2
    im = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(im)
    f_title = ImageFont.truetype(FONT, 32)
    f_sub = ImageFont.truetype(FONT, 21)
    labels = [
        ("01  悬球", "几何极简 / 纯符号｜球与地面还差一道缝", ""),
        ("02  Q", "字母标 / 图即是字｜Q = 球 = Qiu", "主推"),
        ("03  球不落", "文字标 / 纯汉字｜实心是球，空心是没落", "备选"),
    ]
    for i, n in enumerate(names):
        src = Image.open(OUT / f"{n}.png")
        x, y = pad + i * (W + gutter), pad
        im.paste(src, (x, y))
        d.text((x + 4, y + W + 22), labels[i][0], font=f_title, fill="#3A2E28")
        d.text((x + 4, y + W + 62), labels[i][1], font=f_sub, fill="#8A7E76")
        if labels[i][2] == "主推":
            d.text((x + W / 2, y - 30), "主推", font=f_sub, fill=ORANGE, anchor="ma")
    im.save(OUT / "directions-sheet.png")
    print("sheet ok", im.size)


if __name__ == "__main__":
    sheet([d01(), d02(), d03()])
