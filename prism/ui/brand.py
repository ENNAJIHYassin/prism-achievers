# SPDX-License-Identifier: GPL-3.0-or-later
"""The Prism Achievers mark, drawn in code so every place uses the same one: the website's top bar
(style.css: .brand i), the Steam panel (.at-mark), and here the app's tray icon, its .ico, the
installer's pictures and the website's tab icon (tools/make_brand_assets.py).

The mark: a triangle filled with the prism gradient (left to right: pink, amber, green, blue, violet),
on a dark rounded tile wherever it needs to stand on its own (tray, taskbar, browser tab).
"""
from __future__ import annotations

from PIL import Image, ImageDraw

# Same colours and order as the website's --prism gradient.
PRISM = [(0xFF, 0x6B, 0x8B), (0xFF, 0xB8, 0x4D), (0x5E, 0xE0, 0xA0), (0x4F, 0xB3, 0xFF), (0xA7, 0x7B, 0xFF)]
TILE_TOP, TILE_BOTTOM = (0x27, 0x2F, 0x42), (0x14, 0x19, 0x24)
SS = 4                                   # drawn this many times larger, then scaled down: smooth edges


def _lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def gradient(w: int, h: int, stops=PRISM, tilt: float = 0.18) -> Image.Image:
    """Left to right through the stops, tilted slightly downwards (like CSS 100deg)."""
    im = Image.new("RGB", (w, h))
    px = im.load()
    n = len(stops) - 1
    for y in range(h):
        for x in range(w):
            t = min(1.0, max(0.0, (x + tilt * y) / (w + tilt * h)))
            i = min(n - 1, int(t * n))
            px[x, y] = _lerp(stops[i], stops[i + 1], t * n - i)
    return im


def vertical(w: int, h: int, top, bottom) -> Image.Image:
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        d.line([(0, y), (w, y)], fill=_lerp(top, bottom, y / max(1, h - 1)))
    return im


def triangle_points(x: float, y: float, w: float) -> list[tuple[float, float]]:
    """An equilateral triangle w wide, top-left corner of its box at (x, y)."""
    h = w * 0.866
    return [(x + w / 2, y), (x + w, y + h), (x, y + h)]


def mark(size: int) -> Image.Image:
    """The bare triangle on transparent, size x size (centred, a little room around it)."""
    s = size * SS
    w = s * 0.92
    x0, y0 = (s - w) / 2, (s - w * 0.866) / 2 + s * 0.02
    pts = triangle_points(x0, y0, w)
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    # The gradient spans the triangle itself (as CSS spans the element): pink corner to violet corner.
    bw, bh = int(w) + 2, int(w * 0.866) + 2
    fill = gradient(max(8, bw // 8), max(8, bh // 8), tilt=0.08).resize((bw, bh), Image.BILINEAR)
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    layer = Image.new("RGB", (s, s))
    layer.paste(fill, (int(x0), int(y0)))
    im.paste(layer, (0, 0), mask)
    return im.resize((size, size), Image.LANCZOS)


def app_icon(size: int = 64) -> Image.Image:
    """The tile: the mark on a dark rounded square. The app's tray icon, .ico and the browser tab."""
    s = size * SS
    tile = Image.new("L", (s, s), 0)
    ImageDraw.Draw(tile).rounded_rectangle((0, 0, s - 1, s - 1), radius=s * 0.22, fill=255)
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    im.paste(vertical(s, s, TILE_TOP, TILE_BOTTOM), (0, 0), tile)
    m = mark(int(s * (0.74 if size <= 24 else 0.66)))       # a bigger mark where it's tiny (the tray)
    im.alpha_composite(m, ((s - m.width) // 2, (s - m.height) // 2 + int(s * 0.01)))
    return im.resize((size, size), Image.LANCZOS)
