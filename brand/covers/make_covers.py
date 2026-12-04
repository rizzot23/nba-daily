# -*- coding: utf-8 -*-
"""一球不落 · 第二/第三篇固定栏目头图（2026-11-08 建，11-09 分色）

沿用品牌定版：皮棕 #D9925A / 墨 #16131B / 得意黑 SmileySans-Oblique /
纸色浅底。不用比赛照片（版权），只用排版和色块，与 docs/cover.png 同一套语言。

栏目配色（用户 2026-11-09 定：三篇富文本同一套色太疲劳，各用一套）：
  A 战报头条 = 皮棕 / 橙   docs/cover.png（账号主色，不动）
  B 每日英语 = 靛蓝       本文件 02-* + scripts/daily_english.py
  C 留洋周报 = 松绿       本文件 03-* + scripts/ncaa_cn.py
每张图保留左半皮棕色带作为账号识别，右半色带 / 品牌徽章 / 英文副标 /
序号 / 水印换成栏目主色，纸质底与墨色标题三张共享。

每个栏目出两个尺寸，同一个设计：
  *-900x383.png  横版，文章正文顶部 / 头条位，与现有主封面同规格
  *-800x800.png  方形，公众号第 2/3 篇的封面小图（后台按 1:1 裁，直接给方图最稳）

字体：得意黑在 brand/fonts/（.gitignore 排除，按 brand/README.md 下载）；
      小字用 Windows 微软雅黑 + Arial Bold。缺字体时打印提示并退出。

用法：python brand/covers/make_covers.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT.parent / "fonts"
DISPLAY = FONT_DIR / "SmileySans-Oblique.ttf"
BOLD = "C:/Windows/Fonts/msyhbd.ttc"
REG = "C:/Windows/Fonts/msyh.ttc"
LATIN_BOLD = "C:/Windows/Fonts/arialbd.ttf"

LEATHER = (217, 146, 90)
ORANGE = (194, 87, 15)
INK = (22, 19, 27)
PAPER_TOP = (250, 249, 246)
PAPER_BOTTOM = (237, 232, 224)
DIM = (122, 116, 110)
FAINT = (233, 224, 211)
WHITE = (255, 255, 255)

# 与两份富文本脚本的 MAIN / SOFT_3 对应（PIL 用 RGB tuple）
THEME_EN = {"main": (63, 112, 171), "faint": (226, 238, 250)}   # 书卷蓝 #3f70ab（2026-11-09 调浅）
THEME_CN = {"main": (31, 107, 88), "faint": (214, 231, 222)}     # 松绿 #1f6b58

COLUMNS = [
    {
        "file": "02-每日英语",
        "no": "02",
        "cn": "每日英语",
        "cn_square": ["每日", "英语"],
        "en": "ONE WORD A DAY",
        "desc": "在今天的比赛里，捡一个用得上的词句",
        "foot": "一球不落 · 每天一个词句",
        "deco": "“",
        "theme": THEME_EN,
    },
    {
        "file": "03-中国球员留洋",
        "no": "03",
        "cn": "中国球员留洋追踪",
        "cn_square": ["中国球员", "留洋追踪"],
        "en": "CHINESE PLAYERS ABROAD",
        "desc": "NCAA · NJCAA · 美高｜每周一次，一个都不落",
        "foot": "一球不落 · 中国球员留洋周报",
        "deco": "洋",
        "theme": THEME_CN,
    },
]


def font(path, size):
    return ImageFont.truetype(str(path), size)


def fit(draw, text, path, size, max_w):
    """得意黑是斜体，字宽不好估；超宽就缩字号，绝不让它溢出画布。"""
    size = int(size)
    while size > 20:
        f = font(path, size)
        if draw.textlength(text, f) <= max_w:
            return f
        size -= 2
    return font(path, 20)


def ink_text(draw, x, y, text, f, fill):
    """以「着墨框左上角」定位，避开 PIL 以 ascender 顶部定位留下的空白。"""
    box = draw.textbbox((0, 0), text, font=f)
    draw.text((x - box[0], y - box[1]), text, font=f, fill=fill)
    return box[2] - box[0], box[3] - box[1]


def brand_row(draw, x, y, cfg, label_size):
    """栏目主色底白字「球不落」+ 灰字品类说明，与主封面角标一致。"""
    f = font(BOLD, label_size)
    label = "球不落"
    w, h = draw.textbbox((0, 0), label, font=f)[2:]
    pad = int(label_size * 0.55)
    draw.rounded_rectangle([x, y, x + w + pad * 2, y + h + pad], radius=4,
                           fill=cfg["theme"]["main"])
    ink_text(draw, x + pad, y + pad // 2, label, f, WHITE)
    sub = "一球不落 · 栏目 " + cfg["no"]
    fs = font(REG, int(label_size * 0.78))
    sw, sh = draw.textbbox((0, 0), sub, font=fs)[2:]
    ink_text(draw, x + w + pad * 2 + 14, y + (h + pad - sh) // 2, sub, fs, DIM)


def bands(draw, W, H, cfg, thick):
    """上下封口色带：左半皮棕（账号识别）、右半栏目主色，中间留白缝。"""
    draw.rectangle([0, 0, W // 2 - 2, thick], fill=LEATHER)
    draw.rectangle([W // 2 + 2, 0, W, thick], fill=cfg["theme"]["main"])
    draw.rectangle([0, H - thick, W // 2 - 2, H], fill=LEATHER)
    draw.rectangle([W // 2 + 2, H - thick, W, H], fill=cfg["theme"]["main"])


def background(W, H):
    img = Image.new("RGB", (W, H), PAPER_TOP)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        d.line([(0, y), (W, y)],
               fill=tuple(int(PAPER_TOP[i] + (PAPER_BOTTOM[i] - PAPER_TOP[i]) * t) for i in range(3)))
    return img


def deco(draw, cfg, x, y, size, path):
    """极淡的水印大字，只负责透气，不抢标题。"""
    f = font(path, size)
    draw.text((x, y), cfg["deco"], font=f, fill=cfg["theme"]["faint"])


def draw_wide(cfg, W=900, H=383):
    img = background(W, H)
    d = ImageDraw.Draw(img)
    # 从序号下方起画，别和右上角的 02/03 叠在一起
    deco(d, cfg, 668, 112, 210, REG if cfg["deco"] == "“" else DISPLAY)
    bands(d, W, H, cfg, 12)

    brand_row(d, 60, 40, cfg, 21)

    no_f = font(LATIN_BOLD, 64)
    nw, _ = d.textbbox((0, 0), cfg["no"], font=no_f)[2:]
    ink_text(d, W - 60 - nw, 32, cfg["no"], no_f, cfg["theme"]["faint"])

    title = fit(d, cfg["cn"], DISPLAY, 68, 720)
    ink_text(d, 60, 128, cfg["cn"], title, INK)

    en = font(LATIN_BOLD, 20)
    ink_text(d, 62, 224, cfg["en"], en, cfg["theme"]["main"])

    desc = font(REG, 21)
    ink_text(d, 62, 264, cfg["desc"], desc, DIM)

    foot = font(REG, 16)
    fw, fh = d.textbbox((0, 0), cfg["foot"], font=foot)[2:]
    ink_text(d, (W - fw) // 2, H - 12 - 12 - fh, cfg["foot"], foot, DIM)
    return img


def draw_square(cfg, S=800):
    img = background(S, S)
    d = ImageDraw.Draw(img)
    # 水印压在右下，别盖住说明文字（说明行最长会写到 x≈540）
    deco(d, cfg, 558, 498, 232, REG if cfg["deco"] == "“" else DISPLAY)
    bands(d, S, S, cfg, 14)

    brand_row(d, 54, 52, cfg, 24)

    no_f = font(LATIN_BOLD, 108)
    nw, _ = d.textbbox((0, 0), cfg["no"], font=no_f)[2:]
    ink_text(d, S - 54 - nw, 58, cfg["no"], no_f, cfg["theme"]["faint"])

    y = 232
    for line in cfg["cn_square"]:
        f = fit(d, line, DISPLAY, 98, 690)
        _, h = ink_text(d, 54, y, line, f, INK)
        y += h + 24

    en = font(LATIN_BOLD, 27)
    ink_text(d, 56, y + 26, cfg["en"], en, cfg["theme"]["main"])
    desc = font(REG, 23)
    ink_text(d, 56, y + 74, cfg["desc"], desc, DIM)

    foot = font(REG, 18)
    fw, fh = d.textbbox((0, 0), cfg["foot"], font=foot)[2:]
    ink_text(d, (S - fw) // 2, S - 14 - 24 - fh, cfg["foot"], foot, DIM)
    return img


def main():
    missing = [str(p) for p in (DISPLAY, Path(BOLD), Path(REG), Path(LATIN_BOLD)) if not Path(p).exists()]
    if missing:
        print("缺字体，跳过：", ", ".join(missing))
        return 0
    ROOT.mkdir(parents=True, exist_ok=True)
    for cfg in COLUMNS:
        for name, im in (("900x383", draw_wide(cfg)), ("800x800", draw_square(cfg))):
            out = ROOT / f"{cfg['file']}-{name}.png"
            im.save(out, "PNG", optimize=True)
            print(f"{out.name:44s} {out.stat().st_size // 1024:>3} KB  {im.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
