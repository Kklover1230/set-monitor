#!/usr/bin/env python3
"""สร้างรูปปกบทความสรุปตลาดรายวัน 1200x630 โทนเดียวกับเว็บ (ใช้เป็นรูปปกและรูปแชร์ Facebook / LINE)

ใช้ฟอนต์ IBM Plex Sans Thai (assets/fonts/IBMPlexSansThai-*.ttf, สัญญาอนุญาต OFL)
ทดสอบเอง:  python make_cover.py  (สร้าง cover-preview.jpg)
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).parent
FONT_DIR = ROOT / "assets" / "fonts"
W, H = 1200, 630
WHITE = (255, 255, 255)
MINT = (237, 240, 255)       # สีโลโก้/ป้าย
INK = (32, 43, 60)
MUTE = (105, 117, 134)
UP, UP_BG = (22, 134, 91), (232, 245, 239)
DOWN, DOWN_BG = (172, 50, 49), (255, 237, 235)
FLAT, FLAT_BG = (105, 117, 134), (229, 233, 239)


def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / f"IBMPlexSansThai-{weight}.ttf"), size,
                              layout_engine=ImageFont.Layout.RAQM if _raqm() else ImageFont.Layout.BASIC)


def _raqm() -> bool:
    from PIL import features
    return bool(features.check("raqm"))


def background() -> Image.Image:
    """พื้นหลังกรมท่า (#172B4D) + เส้นตาราง แบบเดียวกับรูปแชร์หน้าแรก"""
    top, bot = (34, 64, 111), (23, 43, 77)
    v = Image.linear_gradient("L").resize((W, H))
    h = Image.linear_gradient("L").rotate(90).resize((W, H))
    g = Image.blend(v, h, 0.5)  # ไล่สีทแยงจากมุมซ้ายบน (สว่าง) ไปมุมขวาล่าง (เข้ม)
    g = g.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    img = Image.composite(Image.new("RGB", (W, H), bot), Image.new("RGB", (W, H), top), g)
    d = ImageDraw.Draw(img, "RGBA")
    for x in range(0, W, 60):
        d.line([(x, 0), (x, H)], fill=(255, 255, 255, 14))
    for y in range(0, H, 60):
        d.line([(0, y), (W, y)], fill=(255, 255, 255, 14))
    return img


def fit(d: ImageDraw.ImageDraw, lines: list[str], weight: str, max_w: int, sizes=(76, 70, 64, 58, 52, 46)):
    for s in sizes:
        f = font(weight, s)
        if all(d.textlength(t, font=f) <= max_w for t in lines):
            return f, s
    return font(weight, sizes[-1]), sizes[-1]


def spark(d: ImageDraw.ImageDraw, vals: list[float], box: tuple[int, int, int, int], color) -> None:
    x0, y0, x1, y1 = box
    if len(vals) < 2:
        return
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    pts = [(x0 + (x1 - x0) * i / (len(vals) - 1), y1 - (y1 - y0) * (v - lo) / rng) for i, v in enumerate(vals)]
    fill = [(x0, y1)] + pts + [(x1, y1)]
    d.polygon(fill, fill=color + (30,))
    d.line(pts, fill=color + (255,), width=5, joint="curve")
    ex, ey = pts[-1]
    d.ellipse([ex - 8, ey - 8, ex + 8, ey + 8], fill=color + (255,))


def make_cover(out: Path, lines: list[str], date_th: str, close: float | None = None,
               chg: float | None = None, pct: float | None = None, history: list[float] | None = None) -> Path:
    img = background()
    d = ImageDraw.Draw(img, "RGBA")

    # โลโก้
    d.rounded_rectangle([80, 64, 136, 120], radius=12, fill=MINT)
    d.line([(95, 104), (106, 90), (114, 97), (124, 82)], fill=(23, 43, 77), width=4, joint="curve")
    d.line([(94, 110), (126, 110)], fill=(23, 43, 77), width=3)
    d.text((154, 92), "SET MONITOR", font=font("SemiBold", 30), fill=WHITE, anchor="lm")

    # ป้ายวันที่
    tag = f"สรุปหุ้นไทยวันนี้ · {date_th}"
    tf = font("SemiBold", 26)
    tw = d.textlength(tag, font=tf)
    d.rounded_rectangle([80, 158, 80 + tw + 44, 206], radius=24, fill=(255, 255, 255, 34),
                        outline=(255, 255, 255, 70), width=2)
    d.text((102, 182), tag, font=tf, fill=MINT, anchor="lm")

    # หัวข้อดึงดูด (2–3 บรรทัด)
    lines = [" ".join(t.split()) for t in lines if t and t.strip()][:3] or ["สรุปตลาดหุ้นไทยวันนี้"]
    has_card = close is not None
    max_w = 560 if has_card else 1040
    hf, size = fit(d, lines, "Bold", max_w)
    gap = int(size * 1.32)
    block = gap * len(lines)
    y = 250 + max(0, (300 - block) // 2)
    for n, t in enumerate(lines):  # บรรทัดแรกเน้นสีมิ้นต์ให้สะดุดตา
        d.text((80, y), t, font=hf, fill=MINT if n == 0 and len(lines) > 1 else WHITE, anchor="lt")
        y += gap

    d.text((80, 560), "อ่านสรุปตลาดและข่าวหุ้นวันนี้ทั้งหมด →", font=font("Medium", 24),
           fill=(255, 255, 255, 200), anchor="lm")

    # การ์ดดัชนี SET ด้านขวา
    if has_card:
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle([700, 128, 1130, 512], radius=30, fill=90)
        img.paste((0, 0, 0), (0, 0), mask.filter(ImageFilter.GaussianBlur(18)))
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle([690, 110, 1130, 500], radius=30, fill=WHITE)
        d.text((726, 160), "ดัชนี SET ปิด", font=font("Medium", 26), fill=MUTE, anchor="lm")
        d.text((722, 228), f"{close:,.2f}", font=font("Bold", 74), fill=INK, anchor="lm")
        if chg is not None and pct is not None:
            col, bg = (UP, UP_BG) if chg > 0 else (DOWN, DOWN_BG) if chg < 0 else (FLAT, FLAT_BG)
            txt = f"{abs(chg):,.2f} ({'+' if chg > 0 else '-' if chg < 0 else ''}{abs(pct):.2f}%)"
            pf = font("SemiBold", 28)
            pw = d.textlength(txt, font=pf)
            d.rounded_rectangle([726, 280, 726 + pw + 74, 328], radius=24, fill=bg)
            ax, ay = 760, 304  # ลูกศรขึ้น/ลง (วาดเอง เพราะฟอนต์ไม่มีสัญลักษณ์ ▲▼)
            if chg > 0:
                d.polygon([(ax - 10, ay + 7), (ax + 10, ay + 7), (ax, ay - 9)], fill=col)
            elif chg < 0:
                d.polygon([(ax - 10, ay - 7), (ax + 10, ay - 7), (ax, ay + 9)], fill=col)
            else:
                d.rectangle([ax - 8, ay - 3, ax + 8, ay + 3], fill=col)
            d.text((ax + 22, ay), txt, font=pf, fill=col, anchor="lm")
        else:
            col = UP
        if history and len(history) >= 2:
            spark(d, history, (726, 360, 1094, 470), col)
    img.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    return out


if __name__ == "__main__":
    make_cover(ROOT / "cover-preview.jpg", ["SET ร่วง 5 จุด", "หุ้นพลังงานกดดัน", "จับตาประชุมเฟดคืนนี้"],
               "16 ธ.ค. 2026", 1250.34, -5.2, -0.41,
               [1268, 1262, 1270, 1265, 1258, 1261, 1255, 1259, 1263, 1257, 1250.34])
    print("สร้าง cover-preview.jpg แล้ว")
