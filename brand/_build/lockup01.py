# -*- coding: utf-8 -*-
"""01 悬球 + 文字的几种组合方式（仅供查看效果，不改动网站任何文件）"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = "#FAF7F2"
ORANGE = "#E08A4E"
ORANGE_PALE = "#F2C8A6"
DEEP = "#3A2E28"
MUTED = "#8A7E76"
LINE = "#E6DED6"
FONT = "C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/fonts/SmileySans-Oblique.ttf"
OUT = Path("C:/Users/DAZHAOCAI/WorkBuddy/NBA小程序/brand/_build")


def trim(im):
    g = im.convert("L").point(lambda v: 0 if v > 246 else 255)
    box = g.getbbox()
    return im.crop(box) if box else im


def ball_center_y(im):
    """球心纵坐标：只认实心橙球，不算下面那块浅投影"""
    px = im.load()
    w, h = im.size
    top = bot = None
    for y in range(h):
        if any(px[x, y][1] < 175 for x in range(0, w, 2)):
            if top is None:
                top = y
            bot = y
    return h / 2 if top is None else (top + bot) / 2


def spaced(draw, xy, text, font, fill, gap, anchor="lm"):
    x, y = xy
    total = sum(draw.textlength(c, font=font) for c in text) + gap * (len(text) - 1)
    if anchor == "mm":
        x -= total / 2
    for c in text:
        draw.text((x, y), c, font=font, fill=fill, anchor="lm")
        x += draw.textlength(c, font=font) + gap
    return x


def make_mark(h):
    m = trim(Image.open(OUT / "dir-01.png").convert("RGB"))
    return m.resize((int(m.width * h / m.height), h), Image.LANCZOS), ball_center_y(m) / m.height * h


def draw_mark(px_h, grow=0.0, transparent=False):
    """按目标尺寸直接重画一遍（小尺寸专用）：grow>0 时把影子加厚，
    否则 40px 下影子只有 2 个像素，读起来像一条下划线而不是投影。"""
    S = 8  # 超采样
    u = px_h * S
    im = Image.new("RGBA", (u, u), (0, 0, 0, 0) if transparent else BG)
    d = ImageDraw.Draw(im)
    cx, cy, r = u / 2, u * 0.42, u * 0.30
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ORANGE)
    ew, eh = u * 0.30, u * 0.042 * (1 + grow)
    ey = cy + r + u * 0.085
    d.ellipse((cx - ew / 2, ey - eh / 2, cx + ew / 2, ey + eh / 2), fill=ORANGE_PALE)
    box = (cx - r, cy - r, cx + r, ey + eh / 2)
    im = im.resize((px_h, px_h), Image.LANCZOS)
    cut = im.crop(tuple(int(v / S) for v in box))
    return cut, r / S  # 裁切后球心仍在距顶 r/S 处


W, H = 1280, 1080
im = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(im)
f_cn = ImageFont.truetype(FONT, 46)
f_cn_lg = ImageFont.truetype(FONT, 56)
f_en = ImageFont.truetype(FONT, 15)
f_tag = ImageFont.truetype(FONT, 19)
f_small_cn = ImageFont.truetype(FONT, 21)
f_small_en = ImageFont.truetype(FONT, 10)

LEFT = 76

def tag(y, title, sub):
    d.text((LEFT, y), title, font=f_tag, fill=ORANGE, anchor="lm")
    d.text((LEFT + d.textlength(title, font=f_tag) + 14, y), sub, font=f_en, fill=MUTED, anchor="lm")

# ---- A 横排：标记 + 中文 + 英文副标（文字对齐球心）----
tag(78, "A  横排 · 标记 + 中文 + 英文副标", "与现在网站顶栏的排法一致")
mark, mcy = make_mark(108)
cy = 158
x = LEFT
im.paste(mark, (x, int(cy - mcy)))
tx = x + mark.width + 34
d.text((tx, cy - 15), "一球不落", font=f_cn, fill=DEEP, anchor="lm")
spaced(d, (tx + 2, cy + 28), "EVERY BALL COUNTS", f_en, MUTED, 2)

# ---- B 横排：只留中文 ----
tag(296, "B  横排 · 只留中文", "副标去掉，字放大一档")
cy = 376
x = LEFT
im.paste(mark, (x, int(cy - mcy)))
tx = x + mark.width + 34
d.text((tx, cy), "一球不落", font=f_cn_lg, fill=DEEP, anchor="lm")

# ---- C 竖排：标记在上 ----
tag(516, "C  竖排 · 标记在上", "适合方形位 / 首页大标题上方")
mark_s, mcy_s = make_mark(96)
top = 556
cx = LEFT + 132
im.paste(mark_s, (int(cx - mark_s.width / 2), top))
ty = top + 96 + 46
d.text((cx, ty), "一球不落", font=ImageFont.truetype(FONT, 40), fill=DEEP, anchor="mm")
spaced(d, (cx, ty + 40), "EVERY BALL COUNTS", f_en, MUTED, 3, anchor="mm")

# ---- 右栏：缩小检验（16 / 24 / 32 / 48 像素）----
RX = 820
d.text((RX, 78), "缩小检验", font=f_tag, fill=ORANGE, anchor="lm")
d.text((RX + d.textlength("缩小检验", font=f_tag) + 14, 78), "标签页 / 收藏夹图标里还剩什么",
       font=f_en, fill=MUTED, anchor="lm")
sx = RX
for size in (16, 24, 32, 48):
    mk, mkcy = draw_mark(size, 0.0)
    base = 300
    im.paste(mk, (int(sx), int(base - mkcy)))
    d.text((sx + size / 2, base + 34), f"{size}px", font=f_small_en, fill=MUTED, anchor="mm")
    sx += 108

d.text((RX, 400), "圆角容器里（App / 头像位）", font=f_en, fill=MUTED, anchor="lm")
cv = 132
box = (RX, 424, RX + cv, 424 + cv)
d.rounded_rectangle(box, radius=26, fill="#F6EDE4", outline="#EFE2D5", width=2)
mk, mkcy = draw_mark(int(cv * 0.62), 0.0, transparent=True)
im.paste(mk, (int(RX + cv / 2 - mk.width / 2), int(424 + cv / 2 - mkcy)), mk if mk.mode == "RGBA" else None)

d.line((LEFT, 806, W - LEFT, 806), fill=LINE, width=2)
# ---- D 顶栏实尺寸 ----
tag(846, "D  顶栏实尺寸（标记 40px / 中文 22px / 副标 10px）", "缩小后还立不立得住")
by = 912
for k, (grow, note) in enumerate([(0.0, "原比例"), (0.9, "影子加厚")]):
    mk, mkcy = draw_mark(40, grow)
    bx = LEFT + k * 300
    im.paste(mk, (bx, int(by - mkcy)))
    tx = bx + mk.width + 12
    d.text((tx, by - 7), "一球不落", font=f_small_cn, fill=DEEP, anchor="lm")
    spaced(d, (tx + 1, by + 13), "EVERY BALL COUNTS", f_small_en, MUTED, 1)
    d.text((bx, by + 30), note, font=f_small_en, fill=MUTED, anchor="lm")

rx = W - 360
d.text((rx, 892), "参照 · 现在线上（纯文字字标）", font=f_en, fill=MUTED, anchor="lm")
d.text((rx, 926), "一球不落", font=f_small_cn, fill=DEEP, anchor="lm")

d.line((LEFT, 1000, W - LEFT, 1000), fill=LINE, width=2)
d.text((LEFT, 1030), "预览图，未改动网站任何文件。三种排法任选一种，我再出正式成品。",
       font=f_en, fill=MUTED, anchor="lm")

im.save(OUT / "lockup-01-preview.png")
print("ok", im.size)
