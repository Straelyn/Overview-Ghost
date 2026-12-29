"""Draws icon.png and icon.ico: the Craft gear with the overview's radar inside it. Run: py make_icon.py (needs pillow)"""
import math, os
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__))
GOLD, DIM, DARK, RED, BG = (217, 164, 65), (122, 92, 40), (84, 64, 30), (224, 64, 56), (6, 9, 11)
S = 2048; C = S / 2; U = S / 256


def dot(d, x, y, r, col): d.ellipse([x - r * U, y - r * U, x + r * U, y + r * U], fill=col)


def draw(small=False):
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([5 * U, 5 * U, S - 5 * U, S - 5 * U], radius=34 * U, fill=BG, outline=GOLD, width=round(7 * U))
    n, root, tip = 10, 84 * U, 104 * U
    pts = []
    for i in range(n):
        a = 2 * math.pi * (i + 0.5) / n
        for da, r in ((-0.21, root), (-0.135, tip), (0.135, tip), (0.21, root)):
            pts.append((C + r * math.cos(a + da), C + r * math.sin(a + da)))
    d.polygon(pts, fill=GOLD); dot(d, C, C, 86, GOLD)
    R = 66 if small else 69
    dot(d, C, C, R, BG)
    box = lambda r: [C - r * U, C - r * U, C + r * U, C + r * U]
    d.pieslice(box(R - 5), -90, -38, fill=DARK)
    if not small:
        for r in (46, 24): d.ellipse(box(r), outline=DIM, width=round(4 * U))
        d.line([C - (R - 5) * U, C, C + (R - 5) * U, C], fill=DIM, width=round(3 * U))
        d.line([C, C - (R - 5) * U, C, C + (R - 5) * U], fill=DIM, width=round(3 * U))
    a = math.radians(-38); e = (R - 5) * U
    d.line([C, C, C + e * math.cos(a), C + e * math.sin(a)], fill=GOLD, width=round((9 if small else 5) * U))
    dot(d, C, C, 9 if small else 5, GOLD)
    k = 1.9 if small else 1
    dot(d, C - 34 * U, C + 27 * U, 7.5 * k, RED)
    if not small:
        dot(d, C + 36 * U, C - 28 * U, 7, GOLD); dot(d, C + 14 * U, C + 44 * U, 7, GOLD)
    return im


big, tiny = draw(), draw(True)
at = lambda n: (tiny if n <= 32 else big).resize((n, n), Image.LANCZOS)
at(256).save(os.path.join(HERE, "icon.png"))
sizes = [16, 20, 24, 32, 48, 64, 128, 256]
at(256).save(os.path.join(HERE, "icon.ico"), sizes=[(n, n) for n in sizes], append_images=[at(n) for n in sizes[:-1]])
