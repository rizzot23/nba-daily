# -*- coding: utf-8 -*-
"""生成顶栏字标（透明底）：球不落 + 悬球；输出到 brand/wordmark-a.png"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path("C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序")
FONT = ROOT / "brand/fonts/SmileySans-Oblique.ttf"
OUT = ROOT / "brand/wordmark-a.png"

INK = (33, 28, 24, 255)
ORANGE = (224, 138, 78, 255)
SHADOW = (240, 196, 162, 255)

CHARS = ["球", "不", "落"]
TRACK = -0.06
SIZE = 400          # 先大后小，缩到目标高度
BALL_D = 0.27
GAP_AFTER = 0.17
TARGET_H = 132      # 最终 PNG 高（CSS 里按 29–30px 显示，留 4 倍给高分屏）


def build():
    f = ImageFont.truetype(str(FONT), SIZE)
    tmp = Image.new("RGBA", (10, 10))
    d0 = ImageDraw.Draw(tmp)
    widths = [d0.textlength(c, font=f) for c in CHARS]
    total = sum(widths) + TRACK * SIZE * (len(CHARS) - 1)
    r = BALL_D * SIZE / 2
    sw, sh = r * 2 * 0.62, r * 2 * 0.22

    cap = SIZE * 0.72
    w = int(total + GAP_AFTER * SIZE + r * 2 + SIZE * 0.2)
    h = int(cap + sh + SIZE * 0.2)

    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ybase = SIZE * 0.90
    x = SIZE * 0.02
    for c in CHARS:
        d.text((x, ybase), c, font=f, fill=INK, anchor="ls")
        x += d.textlength(c, font=f) + TRACK * SIZE

    bx = x + GAP_AFTER * SIZE + r
    cy = ybase - cap / 2                 # 球心对齐字心
    d.ellipse((bx - r, cy - r, bx + r, cy + r), fill=ORANGE)
    d.ellipse((bx - sw / 2, ybase - sh, bx + sw / 2, ybase), fill=SHADOW)  # 影子踩基线

    box = im.split()[3].getbbox()
    im = im.crop(box)
    scale = TARGET_H / im.height
    im = im.resize((int(im.width * scale), TARGET_H), Image.LANCZOS)
    return im


im = build()
im.save(OUT)
print("ok", im.size, OUT)

# 反白态：白色字 + 白球（深底上不用于本站，留给第三方场景）
rev = im.copy()
px = rev.load()
for y in range(rev.height):
    for x in range(rev.width):
        p = px[x, y]
        if p[3] == 0:
            continue
        px[x, y] = (255, 255, 255, p[3]) if p[:3] == INK[:3] else p
rev.save(ROOT / "brand/wordmark-a-reverse.png")
print("ok2", rev.size)
