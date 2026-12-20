# SPDX-License-Identifier: GPL-3.0-or-later
"""Achievement popups: a Steam-like card that slides up in the bottom-right corner.

Tiers: Silver, Gold, Diamond, and Master (unlocking every other achievement); see tiers.py.
Each tier has its own colour and sound; Master gets a bigger green card with a glow, a shimmer
sweep and sparkles, and stays on screen longer.

The window is always on top, click-through and never takes focus (taking focus can minimize a
fullscreen game). It shows over windowed and borderless-fullscreen games; true exclusive
fullscreen cannot be drawn over without injecting into the game, which we don't do.

Run as a process that reads one JSON popup per line on stdin (the tracker starts it):
    {"title": ..., "description": ..., "points": 5, "tier": "silver", "game": "Undertale"}
`python -m prism popup --demo` shows one of each tier. `python -m prism popup --preview DIR` writes GIFs.
"""
from __future__ import annotations

import json
import math
import random
import sys
import threading
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

TIERS = {
    #            accent           badge light       badge dark       label
    "silver":  ((190, 205, 220), (235, 242, 250), (110, 125, 145), "SILVER"),
    "gold":    ((240, 196, 70), (255, 232, 140), (160, 110, 20), "GOLD"),
    "diamond": ((140, 220, 255), (225, 248, 255), (40, 110, 160), "DIAMOND"),
    "master":  ((60, 214, 130), (205, 255, 226), (10, 118, 62), "MASTER"),
}
SHOW_SECONDS = {"silver": 5.0, "gold": 5.0, "diamond": 5.5, "master": 9.5, "tracking": 5.5}
MASTER_FOLD_AT = 7.6        # seconds after appearing: the card folds back up (master_close plays)
MASTER_UNFOLD = (0.35, 0.85)  # it arrives as just the badge, then unfolds with the boom of master_open

from prism.core.tiers import tier_for  # noqa: E402,F401  (Silver, Gold, Diamond, Master; badges.py uses popup.tier_for)




# --------------------------------------------------------------------------
# Drawing

_FONT_CACHE: dict = {}


def _font(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _FONT_CACHE:
        names = (["segoeuib.ttf", "C:/Windows/Fonts/segoeuib.ttf", "DejaVuSans-Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"] if bold else
                 ["segoeui.ttf", "C:/Windows/Fonts/segoeui.ttf", "DejaVuSans.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"])
        for n in names:
            try:
                _FONT_CACHE[key] = ImageFont.truetype(n, size)
                break
            except OSError:
                continue
        else:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def _vgradient(w: int, h: int, top, bottom) -> Image.Image:
    g = Image.new("RGB", (1, h))
    for y in range(h):
        k = y / max(1, h - 1)
        g.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * k) for i in range(3)))
    return g.resize((w, h))


def badge(tier: str, letter: str, size: int, icon: Path | None = None) -> Image.Image:
    """The achievement's own icon if it has one, else a medal in the tier's colours."""
    if icon and Path(icon).is_file():
        try:
            return Image.open(icon).convert("RGBA").resize((size, size), Image.LANCZOS)
        except OSError:
            pass
    s = size * 4                                       # draw big, shrink: smooth edges
    _, light, dark, _ = TIERS[tier]
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    disc = _vgradient(s, s, light, dark).convert("RGBA")
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).ellipse((s * 0.06, s * 0.06, s * 0.94, s * 0.94), fill=255)
    img.paste(disc, (0, 0), mask)
    d = ImageDraw.Draw(img)
    d.ellipse((s * 0.06, s * 0.06, s * 0.94, s * 0.94), outline=(255, 255, 255, 90), width=s // 40)
    d.ellipse((s * 0.17, s * 0.17, s * 0.83, s * 0.83), outline=dark + (200,), width=s // 32)
    if tier == "master":                               # a little crown
        cx, top = s / 2, s * 0.24
        d.polygon([(cx - s * .16, top + s * .1), (cx - s * .1, top), (cx, top + s * .07),
                   (cx + s * .1, top), (cx + s * .16, top + s * .1)], fill=(230, 255, 240, 235))
    f = _font(int(s * (0.36 if tier == "master" else 0.42)), bold=True)
    y_off = s * 0.06 if tier == "master" else 0
    d.text((s / 2, s / 2 + y_off), (letter or "?")[:1].upper(), font=f, anchor="mm",
           fill=(255, 255, 255, 240), stroke_width=s // 60, stroke_fill=dark + (255,))
    return img.resize((size, size), Image.LANCZOS)


def _fit(text: str, font, width: int) -> str:
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text + "…"


def card_size(tier: str, scale: float = 1.0) -> tuple[int, int]:
    if tier == "tracking":                                  # "Now tracking" card: room for a progress bar
        return int(356 * scale), int(96 * scale)
    w, h = (392, 104) if tier == "master" else (356, 84)   # room for tier, points and rarity on one line
    return int(w * scale), int(h * scale)


def render_tracking(p: dict, scale: float = 1.0) -> Image.Image:
    """The quiet card shown when a game starts being tracked: the game, and your progress so far."""
    W, H = card_size("tracking", scale)
    u = scale
    img = _vgradient(W, H, (42, 52, 66), (22, 27, 36)).convert("RGBA")
    d = ImageDraw.Draw(img)
    blue = (47, 134, 246)
    d.rectangle((0, 0, W - 1, H - 1), outline=(70, 84, 102), width=1)
    d.rectangle((0, 0, int(3 * u) - 1, H - 1), fill=blue)
    icon_size = int(60 * u)
    pad = int(12 * u)
    by = (H - icon_size) // 2
    img.alpha_composite(badge("master", p.get("letter") or p.get("game", "?"), icon_size, p.get("icon")), (pad, by))
    d = ImageDraw.Draw(img)
    x = pad + icon_size + int(12 * u)
    tw = W - x - int(14 * u)
    d.text((x, int(12 * u)), "Now tracking", font=_font(int(12 * u)), fill=(162, 174, 190))
    d.text((x, int(28 * u)), _fit(p.get("game", ""), _font(int(15 * u), bold=True), tw),
           font=_font(int(15 * u), bold=True), fill=(255, 255, 255))
    got, total = p.get("got", 0), p.get("total", 0)
    pct = round(100 * got / total) if total else 0
    sub = f"{got} of {total} earned, {pct}%, {p.get('pts', 0)} of {p.get('total_pts', 0)} points"
    d.text((x, int(52 * u)), _fit(sub, _font(int(11 * u)), tw), font=_font(int(11 * u)), fill=(200, 208, 218))
    y0, bh = int(72 * u), max(3, int(6 * u))
    d.rounded_rectangle((x, y0, x + tw, y0 + bh), radius=bh // 2, fill=(61, 68, 80))
    if pct:
        d.rounded_rectangle((x, y0, x + max(bh, int(tw * pct / 100)), y0 + bh), radius=bh // 2, fill=blue)
    return img


def render(p: dict, t: float = 0.0, scale: float = 1.0) -> Image.Image:
    """The card at time t seconds after it appeared (only Master animates)."""
    if p.get("tier") == "tracking":
        return render_tracking(p, scale)
    tier = p.get("tier", "silver")
    accent, light, dark, label = TIERS[tier]
    W, H = card_size(tier, scale)
    u = scale
    img = _vgradient(W, H, (42, 52, 66), (22, 27, 36)).convert("RGBA")   # Steam-like dark blue-grey
    d = ImageDraw.Draw(img)
    master = tier == "master"

    if master:                                          # deep green wash + glowing border
        wash = _vgradient(W, H, (18, 82, 52), (8, 32, 22)).convert("RGBA")
        img = Image.blend(img, wash, 0.75)
        d = ImageDraw.Draw(img)
        pulse = 0.65 + 0.35 * math.sin(t * 3.2)
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for i, a in enumerate((70, 45, 25)):
            gd.rectangle((i * 2 * u, i * 2 * u, W - 1 - i * 2 * u, H - 1 - i * 2 * u),
                         outline=accent + (int(a * pulse),), width=int(3 * u))
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(2 * u)))
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W - 1, H - 1), outline=light + (255,), width=max(1, int(2 * u)))
    else:
        d.rectangle((0, 0, W - 1, H - 1), outline=(70, 84, 102), width=1)
        d.rectangle((0, 0, int(3 * u) - 1, H - 1), fill=accent)          # tier stripe

    icon_size = int((72 if master else 60) * u)
    pad = int((16 if master else 12) * u)
    bx, by = pad, (H - icon_size) // 2
    img.alpha_composite(badge(tier, p.get("letter") or p.get("game", "?"), icon_size, p.get("icon")), (bx, by))
    d = ImageDraw.Draw(img)
    x = bx + icon_size + int((16 if master else 12) * u)   # Master: the text starts where the folded tile ends
    tw = W - x - int(12 * u)
    size = (17 if master else 15)
    big = _font(int(size * u), bold=True)
    while big.getlength(p.get("title", "")) > tw and size > 12:      # shrink a little before trimming
        size -= 1
        big = _font(int(size * u), bold=True)
    head = "MASTERED!" if master else "Achievement Unlocked"
    if p.get("mode") == "casual":
        head += " · Casual"
    elif p.get("mode") == "verified_again":
        head = "Now Verified"
    d.text((x, int((16 if master else 14) * u)), head, font=_font(int(12 * u), bold=master),
           fill=(light if master else (162, 174, 190)))
    d.text((x, int((33 if master else 31) * u)), _fit(p.get("title", ""), big, tw), font=big, fill=(255, 255, 255))
    pts = p.get("points")
    sub = f"{label}" + (f"  ·  {pts} pts" if pts else "")
    if master and p.get("game"):
        sub = f"{label}  ·  {p['game']}"
    sub_font = _font(int(11 * u), bold=True)
    room = W - x - int(12 * u)
    if rarity(p):                                       # the rarity sits at the right of this line: leave it room
        _, rl, rs = rarity(p)
        room -= int(_font(int(10 * u), bold=True).getlength(f"{rl} · {p['rarity']:.1f}%") + (16 if rs >= 0.4 else 0) * u + 10 * u)
    d.text((x, int((58 if master else 54) * u)), _fit(sub, sub_font, room), font=sub_font, fill=accent)
    if p.get("description") and not master:
        pass  # Steam's toast shows only the name; the description is in the overlay/site

    if master:                                          # shimmer sweep + sparkles
        sweep = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sweep)
        cycle = 2.4
        pos = ((t % cycle) / cycle) * (W + H * 2) - H
        for k in range(int(28 * u)):
            a = int(90 * (1 - abs(k - 14 * u) / (14 * u)))
            sd.line((pos + k, 0, pos + k - H * 0.6, H), fill=(225, 255, 238, max(0, a)))
        img.alpha_composite(sweep)
        rng = random.Random(7)
        d = ImageDraw.Draw(img)
        for i in range(14):
            if i % 3 == 0:                               # around the badge
                sx, sy = rng.uniform(0.03, 0.30) * W, rng.uniform(0.1, 0.9) * H
            else:                                        # along the top and bottom edges
                sx = rng.uniform(0.32, 0.97) * W
                sy = rng.choice((rng.uniform(0.06, 0.16), rng.uniform(0.86, 0.94))) * H
            ph = rng.uniform(0, 6.28)
            b = max(0.0, math.sin(t * 4 + ph))
            r = (1.2 + 2.6 * b) * u
            if b > 0.05:
                c = (225, 255, 238, int(230 * b))
                d.line((sx - r * 2, sy, sx + r * 2, sy), fill=c, width=1)
                d.line((sx, sy - r * 2, sx, sy + r * 2), fill=c, width=1)
                d.ellipse((sx - r / 2, sy - r / 2, sx + r / 2, sy + r / 2), fill=c)
    if rarity(p):
        img = _prismatic(img, p, t, u)
    return img


def rarity(p: dict):
    """(key, label, glow strength 0..1) from the payload's % of players, or None (see tiers.py)."""
    from prism.core.tiers import rarity_of
    return rarity_of(p.get("rarity"))


def glows(p: dict) -> bool:
    r = rarity(p)
    return bool(r and r[2] > 0)


def rare_sound(p: dict) -> bool:
    from prism.core.tiers import RARE_SOUND_FROM
    r = rarity(p)
    return bool(r and r[0] in RARE_SOUND_FROM)


def _hue(h: float) -> tuple[int, int, int]:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, 0.45, 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


def _prismatic(img: Image.Image, p: dict, t: float, u: float) -> Image.Image:
    """Rarity on top of any tier: the label and % at the bottom right, and the Prismatic glow (a
    rainbow-crystal border that flows around the card, with glints) whose strength follows the rarity:
    none for Common, a faint line for Uncommon, up to a thick glowing border with sparkles for Ultra Rare."""
    key, label, s = rarity(p)
    W, H = img.size
    img = img.copy()
    if s > 0:
        over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(over)
        per = 2 * (W + H)
        step = max(2, int(4 * u))
        bw = max(1, int((1 + 3 * s) * u))                 # border: 1 px (Uncommon) to 4 px (Ultra Rare)
        alpha = int(110 + 140 * s)
        speed = 0.15 + 0.3 * s                            # rarer flows faster
        for k in range(0, per, step):                     # walk the border; colour flows with time
            c = _hue(k / per - t * speed) + (alpha,)
            if k < W:
                od.rectangle((k, 0, k + step, bw), fill=c)
            elif k < W + H:
                y = k - W
                od.rectangle((W - bw - 1, y, W - 1, y + step), fill=c)
            elif k < 2 * W + H:
                x = W - (k - W - H)
                od.rectangle((x - step, H - bw - 1, x, H - 1), fill=c)
            else:
                y = H - (k - 2 * W - H)
                od.rectangle((0, y - step, bw, y), fill=c)
        if s >= 0.4:                                      # Rare and up: a soft halo, wider the rarer
            img.alpha_composite(over.filter(ImageFilter.GaussianBlur((1 + 4 * s) * u)))
        if s >= 0.95:                                     # Ultra Rare: a second, wider halo
            img.alpha_composite(over.filter(ImageFilter.GaussianBlur(9 * u)))
        img.alpha_composite(over)
    d = ImageDraw.Draw(img)
    # the rarity at the bottom right, on the tier/points line; a small diamond from Rare up
    txt = f"{label} · {p['rarity']:.1f}%"
    f = _font(int(10 * u), bold=True)
    tw = f.getlength(txt)
    x1, y1 = W - int(12 * u) - tw, int((59 if p.get("tier") == "master" else 55) * u)
    colour = _hue(t * 0.35 + 0.5) + (255,) if s >= 0.4 else ((205, 215, 235, 255) if s > 0 else (150, 160, 175, 255))
    if s >= 0.4:
        dx, dy, r = x1 - int(9 * u), y1 + int(6 * u), int(5 * u)
        d.polygon([(dx, dy - r), (dx + r * 0.8, dy), (dx, dy + r), (dx - r * 0.8, dy)], fill=_hue(t * 0.5) + (255,))
    d.text((x1, y1), txt, font=f, fill=colour)
    glints = int(round(10 * s)) if s >= 0.4 else 0        # Rare 4-5, Very Rare 7, Ultra Rare 10
    rng = random.Random(11)
    for i in range(glints):
        sx, sy = rng.uniform(0.02, 0.98) * W, rng.choice((rng.uniform(0.03, 0.12), rng.uniform(0.88, 0.97))) * H
        b = max(0.0, math.sin(t * 5 + i * 1.7))
        if b > 0.1:
            rr = (1.2 + 3.2 * s * b) * u
            c = _hue(i / max(1, glints) + t * 0.3) + (int(255 * b),)
            d.line((sx - rr * 2, sy, sx + rr * 2, sy), fill=c, width=1)
            d.line((sx, sy - rr * 2, sx, sy + rr * 2), fill=c, width=1)
    return img


def master_width(t: float, W: int, H: int) -> int:
    """Master unfolds from a badge-sized tile to the full card, then folds back."""
    a, b = MASTER_UNFOLD
    k = min(1.0, max(0.0, (t - a) / (b - a)))
    if t > MASTER_FOLD_AT:
        k = min(k, max(0.0, 1 - (t - MASTER_FOLD_AT) / 0.5))
    k = 1 - (1 - k) ** 3
    tile = H                             # a square: the medal (72) with equal margins (16) all round
    return int(tile + (W - tile) * k)


def frame(p: dict, t: float, scale: float = 1.0) -> Image.Image:
    """What is on screen at time t: the card, or for Master the part of it unfolded so far."""
    img = render(p, t, scale)
    if p.get("tier") != "master":
        return img
    W, H = img.size
    w = master_width(t, W, H)
    if w >= W:
        return img
    part = img.crop((0, 0, w, H))
    d = ImageDraw.Draw(part)
    d.rectangle((0, 0, w - 1, H - 1), outline=TIERS["master"][1] + (255,), width=max(1, int(2 * scale)))
    return part


def preview(p: dict, path: Path, scale: float = 1.0) -> None:
    """Animated GIF of the popup sliding in, holding, and sliding out, over a dark 'game' backdrop."""
    tier = p["tier"]
    W, H = card_size(tier, scale)
    BW, BH = W + 40, H + 40
    frames, fps = [], 25
    total = SHOW_SECONDS[tier] if tier == "master" else 2.6
    for i in range(int(total * fps)):
        t = i / fps
        slide = min(1.0, t / 0.35, max(0.0, (total - t) / 0.35))
        ease = 1 - (1 - slide) ** 3
        bg = Image.new("RGBA", (BW, BH), (12, 12, 16, 255))
        card = frame(p, t, scale)
        y = int(BH - 10 - (H + 10) * ease)
        bg.alpha_composite(card, (BW - card.width - 20, y))
        frames.append(bg.convert("RGB").convert("P", palette=Image.ADAPTIVE, colors=255))
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=int(1000 / fps), loop=0, optimize=False)


# --------------------------------------------------------------------------
# On-screen window (Windows, and Linux desktops with Tk)

class Overlay:
    """Shows popups bottom-right one at a time (a queue), without ever taking focus."""
    MARGIN, GAP, FPS = 16, 8, 60

    def __init__(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.active: list[dict] = []
        self.lock = threading.Lock()
        self.pending: list[dict] = []
        self.queue: list[dict] = []
        self.next_at = 0.0
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            self.scale = self.root.winfo_fpixels("1i") / 96
        except Exception:
            self.scale = 1.0
        self.root.after(15, self._tick)

    def push(self, p: dict) -> None:
        with self.lock:
            self.pending.append(p)

    def _make_window(self, p: dict) -> dict:
        from PIL import ImageTk
        tk = self.tk
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        W, H = card_size(p["tier"], self.scale)
        label = tk.Label(win, bd=0, highlightthickness=0)
        label.pack()
        win.geometry(f"{W}x{H}+{-10000}+{-10000}")
        win.update_idletasks()
        _no_focus_click_through(win)
        if p["tier"] != "tracking":                     # the "Now tracking" card is silent
            _play(p["tier"] + ("_rare" if rare_sound(p) else ""))
        return {"p": p, "win": win, "label": label, "start": time.monotonic(), "W": W, "H": H,
                "photo": None, "ImageTk": ImageTk, "y": None}

    def _tick(self) -> None:
        with self.lock:
            new, self.pending = self.pending, []
        self.queue.extend(new)
        # One popup at a time, like a queue: each gets its full animation and sound.
        if not self.active and self.queue and time.monotonic() >= self.next_at:
            self.active.append(self._make_window(self.queue.pop(0)))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        now = time.monotonic()
        base = sh - int(self.MARGIN * self.scale) - int(40 * self.scale)   # above the taskbar
        keep = []
        for a in self.active:
            t = now - a["start"]
            total = SHOW_SECONDS[a["p"]["tier"]]
            if t > total:
                a["win"].destroy()
                self.next_at = now + 0.4                # a short breath before the next one
                continue
            slide = min(1.0, t / 0.35, max(0.0, (total - t) / 0.35))
            ease = 1 - (1 - slide) ** 3
            target = base - a["H"]
            for other in keep:
                target -= other["H"] + int(self.GAP * self.scale)
            y = int(sh + (target - sh) * ease)
            x = sw - a["W"] - int(self.MARGIN * self.scale)
            animate = (a["p"]["tier"] == "master" or glows(a["p"])) and now - a.get("drawn", 0) >= 1 / 30
            if a["p"]["tier"] == "master":
                if t > MASTER_FOLD_AT and not a.get("closed"):
                    a["closed"] = True
                    _play("master_close")
            if animate or a["photo"] is None:
                a["drawn"] = now
                img = frame(a["p"], t, self.scale)
                a["photo"] = a["ImageTk"].PhotoImage(img.convert("RGB"))
                a["label"].configure(image=a["photo"])
                a["w_now"] = img.width
            w_now = a.get("w_now", a["W"])
            x = sw - w_now - int(self.MARGIN * self.scale)
            a["win"].geometry(f"{w_now}x{a['H']}+{x}+{y}")
            a["win"].attributes("-topmost", True)
            keep.append(a)
        self.active = keep
        self.root.after(int(1000 / self.FPS), self._tick)

    def run(self) -> None:
        self.root.mainloop()


def _play(name: str) -> None:
    try:
        from prism.ui import sounds
        sounds.play(name)
    except Exception:
        pass


def _no_focus_click_through(win) -> None:
    """Windows: mouse clicks pass through, never activated, hidden from alt-tab."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        GWL_EXSTYLE = -20
        WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
        WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x80, 0x8000000, 0x8
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, 0, 245, 0x2)     # LWA_ALPHA
    except Exception:
        pass


# --------------------------------------------------------------------------

# Test popups: made-up achievements (no game's), one per tier, each at its own rarity so the glow shows
# too. The tray's "Test popup" menu plays them; --preview and --demo use them as well.
TEST_POPUPS = {
    "silver": {"title": "First Steps", "points": 5, "tier": "silver", "letter": "P", "rarity": 62.0},
    "gold": {"title": "On a Roll", "points": 15, "tier": "gold", "letter": "P", "rarity": 24.0},
    "diamond": {"title": "Against the Odds", "points": 45, "tier": "diamond", "letter": "P", "rarity": 4.8},
    "master": {"title": "Master of Everything", "points": 100, "tier": "master", "letter": "P", "rarity": 0.9},
}
DEMO = [
    TEST_POPUPS["silver"],
    TEST_POPUPS["gold"],
    {"title": "Hidden Path", "points": 45, "tier": "diamond", "letter": "P", "rarity": 14.2},
    {"title": "Steady Hands", "points": 15, "tier": "gold", "letter": "P", "rarity": 7.6},
    TEST_POPUPS["diamond"],
    TEST_POPUPS["master"],
]


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["--preview"]:
        out = Path(args[1] if len(args) > 1 else "test-output/popup-preview")
        out.mkdir(parents=True, exist_ok=True)
        for i, p in enumerate(DEMO, 1):
            name = f"{i}_{p['tier']}_{rarity(p)[0]}.gif"
            preview(p, out / name)
            print("wrote", out / name)
        return
    ov = Overlay()
    if args[:1] == ["--demo"]:
        delay = float(args[1]) if len(args) > 1 else 0.0

        def feed():
            if delay:
                print(f"Popups start in {delay:g} seconds: switch to your game now.", flush=True)
                time.sleep(delay)
            items = DEMO
            for p in items:
                ov.push(p)                       # queued: they play one after another
            total = sum(SHOW_SECONDS[p["tier"]] + 0.4 for p in items) + 1.0
            time.sleep(total)
            ov.root.after(0, ov.root.destroy)
        threading.Thread(target=feed, daemon=True).start()
    else:
        def feed():
            for line in sys.stdin:
                try:
                    ov.push(json.loads(line))
                except ValueError:
                    continue
            time.sleep(10)                               # let the last popups finish
            ov.root.after(0, ov.root.destroy)
        threading.Thread(target=feed, daemon=True).start()
    ov.run()


if __name__ == "__main__":
    main()
