#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Makes every picture of the Prism Achievers mark that isn't drawn live (brand.py draws the mark):

    assets/app.ico                       the app and installer icon (16 to 256 px)
    assets/wizard-<scale>.bmp            the installer's side picture (welcome and finish pages)
    assets/wizard-small-<scale>.bmp      the installer's corner picture (the other pages)
    server/public/favicon.svg|.ico       the website's tab icon
    server/public/apple-touch-icon.png   phones' home-screen icon

    python packaging/make_brand_assets.py           the app's icon and the installer's pictures (build_app.bat runs it)
    python packaging/make_brand_assets.py --site    also the website's icons, run inside the website's repository

The wordmark uses Rubik, the website's font (packaging/fonts, SIL Open Font License).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from prism.ui import brand  # noqa: E402

FONTS = ROOT / "packaging" / "fonts"
ASSETS = ROOT / "assets"
# The website's tab and phone icons, when this runs inside the website's repository (this one is its app/).
PUBLIC = next((d for d in (ROOT.parent / "server" / "public", ROOT / "server" / "public") if d.is_dir()), None)
SCALES = [100, 125, 150, 175, 200]           # Windows display scaling: Inno Setup picks the closest
SIDE = (164, 314)                            # the side picture at 100% (Inno Setup's modern wizard)
SMALL = 55
WINDOW = (255, 255, 255)                     # the wizard's page background behind the corner picture


def side_picture(scale: int) -> Image.Image:
    """Dark panel, the mark, the name stacked, a thin prism line under it (like the website's top bar)."""
    w, h = round(SIDE[0] * scale / 100), round(SIDE[1] * scale / 100)
    k = scale / 100
    im = brand.vertical(w, h, brand.TILE_TOP, brand.TILE_BOTTOM).convert("RGBA")
    m = brand.mark(round(78 * k))
    top = round(h * 0.27)
    im.alpha_composite(m, ((w - m.width) // 2, top))
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype(str(FONTS / "Rubik-SemiBold.ttf"), round(21 * k))
    y = top + m.height + round(18 * k)
    for word in ("Prism", "Achievers"):
        tw = d.textlength(word, font=font)
        d.text(((w - tw) / 2, y), word, font=font, fill=(255, 255, 255))
        y += round(26 * k)
    line_w, line_h = round(56 * k), max(2, round(3 * k))
    line = brand.gradient(line_w, 1).resize((line_w, line_h))
    im.paste(line, ((w - line_w) // 2, y + round(12 * k)))
    small = ImageFont.truetype(str(FONTS / "Rubik-Regular.ttf"), round(10.5 * k))
    note = "Achievements for PC games"
    for i, text in enumerate((note, "that never had them")):
        tw = d.textlength(text, font=small)
        d.text(((w - tw) / 2, h - round(46 * k) + i * round(14 * k)), text, font=small, fill=(150, 160, 178))
    return im.convert("RGB")


def corner_picture(scale: int) -> Image.Image:
    n = round(SMALL * scale / 100)
    im = Image.new("RGBA", (n, n), WINDOW + (255,))
    tile = brand.app_icon(round(n * 0.86))
    im.alpha_composite(tile, ((n - tile.width) // 2, (n - tile.height) // 2))
    return im.convert("RGB")


def favicon_svg() -> str:
    stops = "".join(f'<stop offset="{i / (len(brand.PRISM) - 1):.2f}" stop-color="#{r:02x}{g:02x}{b:02x}"/>'
                    for i, (r, g, b) in enumerate(brand.PRISM))
    top = "#%02x%02x%02x" % brand.TILE_TOP
    bottom = "#%02x%02x%02x" % brand.TILE_BOTTOM
    # The triangle as brand.app_icon places it: 64% of the tile wide, centred.
    tw = 0.64 * 0.92 * 64
    th = tw * 0.866
    x0, y0 = (64 - tw) / 2, (64 - th) / 2 + 0.64 * 64 * 0.02 + 0.64
    pts = f"{x0 + tw / 2:.2f},{y0:.2f} {x0 + tw:.2f},{y0 + th:.2f} {x0:.2f},{y0 + th:.2f}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            f'<defs><linearGradient id="t" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/>'
            f'<stop offset="1" stop-color="{bottom}"/></linearGradient>'
            f'<linearGradient id="p" x1="0" y1="0.4" x2="1" y2="0.6">{stops}</linearGradient></defs>'
            f'<rect width="64" height="64" rx="14" fill="url(#t)"/><polygon points="{pts}" fill="url(#p)"/></svg>\n')


def main() -> int:
    ASSETS.mkdir(exist_ok=True)
    big = brand.app_icon(256)
    big.save(ASSETS / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    for sc in SCALES:
        side_picture(sc).save(ASSETS / f"wizard-{sc}.bmp")
        corner_picture(sc).save(ASSETS / f"wizard-small-{sc}.bmp")
    print("assets/: app.ico, wizard pictures")
    if "--site" in sys.argv and PUBLIC:              # only when asked: the website keeps its own copies
        (PUBLIC / "favicon.svg").write_text(favicon_svg(), encoding="utf-8")
        brand.app_icon(64).save(PUBLIC / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
        touch = Image.new("RGBA", (180, 180), brand.TILE_BOTTOM + (255,))
        touch.alpha_composite(brand.app_icon(180))       # phones round the corners themselves
        touch.convert("RGB").save(PUBLIC / "apple-touch-icon.png")
        print(f"{PUBLIC}: favicon.svg, favicon.ico, apple-touch-icon.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
