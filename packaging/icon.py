"""画软件图标，和页面左上角的一样。改了才需要重跑：uv run --with pillow packaging/icon.py"""
from pathlib import Path

from PIL import Image, ImageDraw

N = 1024
here = Path(__file__).parent


def draw(pad: int) -> Image.Image:
    """pad：四周留白。Mac 图标习惯留一圈，Windows 的占满。"""
    k = 4
    img = Image.new("RGBA", (N * k, N * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    a, size = pad * k, (N - 2 * pad) * k
    d.rounded_rectangle((a, a, a + size, a + size), radius=size * 0.22, fill="#1f56c3")
    at = lambda x, y: (a + x / 24 * size, a + y / 24 * size)
    w = round(1.8 / 24 * size)
    for line in ([(6, 6), (6, 18), (18, 18)], [(8.5, 14), (11.5, 11), (13.5, 13), (17.5, 8)]):
        pts = [at(*p) for p in line]
        d.line(pts, fill="white", width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill="white")
    return img.resize((N, N), Image.LANCZOS)


draw(100).save(here / "icon.icns")
draw(0).save(here / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
