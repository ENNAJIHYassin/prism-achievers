# SPDX-License-Identifier: GPL-3.0-or-later
"""Unlock popups drawn by Steam itself, for when Steam's own interface is what's on screen.

In a Steam Deck's Game Mode (SteamOS, or any gamescope session), our own popup window can't be seen: only Steam's
interface and the game are on screen. (On Windows our own popup shows over Big Picture and over windowed and borderless
games, so it's always ours there, with its slide and its longer Master animation.) Steam's interface keeps its notifications in one place (NotificationStore, in its SharedJSContext
page, reached over the same debugging port as the Steam panel), and that's where its achievement popups come from. So
for those cases we hand Steam an achievement notification of our own: it shows it like one of its own, over the game
too when its overlay is running there.

What we add to Steam's popup:
  - our badge, title, description, unlock time and rarity (the fields of Steam's achievement notification);
  - our look: the tier's colour, the rarity glow and the Master animation. The address of the badge carries a small
    marker after a '#' (Steam ignores it when loading the picture); steam_panel.js, which the Steam panel puts in
    every Steam window, finds that marker in the popup and adds our styles to it;
  - our sound: the app plays it (sounds.py), and Steam's own sound is skipped for our popups.

Everywhere else the app's own popup is used, as before. Steam's popup on Windows was tried and works (in Big Picture,
and over games where Steam's overlay runs), but ours is the better one wherever it can be seen.
"""
from __future__ import annotations

import base64
import io
import json
import os
import queue
import sys
import threading
import time
import urllib.parse
from pathlib import Path

MARK = "#pa="                 # after a badge's address: what steam_panel.js needs to style the popup
STEAM_SHOWS_SECONDS = 5.5     # Steam shows an achievement popup for 5 s; the next one waits until it's gone
MASTER_CLOSE_AT = 4.2         # Master: master_close plays as Steam's popup is about to leave
BIG_PICTURE = "steam big picture mode"

# Runs in SharedJSContext. Steam's TestAchievement builds an achievement notification (a protobuf message) and hands
# its bytes to this.OnNotification(id, 5, bytes), the way real achievement popups arrive. Steam's own OnNotification
# can't be replaced (the store's methods are read-only), so TestAchievement runs on a stand-in whose OnNotification
# keeps the bytes. Ours go in the same fields (by number: 3 name, 4 description, 5 image_url, 7 rtime_unlocked,
# 11 global_achieved_pct), and the bytes go to Steam's OnNotification. If that ever stops working, the same message
# is built by hand. Also: Steam's notification sound is skipped for our popups (their badge address has MARK).
SEND_JS = r"""
(async (appid, ours) => {
  const out = {ok: false};
  const ns = window.NotificationStore;
  if (!ns) { out.why = 'no NotificationStore'; return out; }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const td = new TextDecoder('utf-8', {fatal: true}), te = new TextEncoder();
  const decode = (b) => {
    b = b instanceof Uint8Array ? b : new Uint8Array(b);
    const f = []; let i = 0;
    const vi = () => { let r = 0n, s = 0n; for (;;) { const x = b[i++]; r |= BigInt(x & 127) << s; s += 7n; if (!(x & 128)) return r; } };
    while (i < b.length) {
      const key = Number(vi()), fn = key >> 3, wt = key & 7;
      if (wt === 0) f.push({fn, wt, v: vi()});
      else if (wt === 2) { const n = Number(vi()), raw = b.slice(i, i + n); i += n; let text = null; try { text = td.decode(raw); } catch (e) {} f.push({fn, wt, raw, text}); }
      else if (wt === 5) { f.push({fn, wt, raw: b.slice(i, i + 4)}); i += 4; }
      else if (wt === 1) { f.push({fn, wt, raw: b.slice(i, i + 8)}); i += 8; }
      else throw new Error('wire type ' + wt);
    }
    return f;
  };
  const encode = (f) => {
    const p = [];
    const vi = (v) => { v = BigInt(v); const a = []; do { let x = Number(v & 127n); v >>= 7n; if (v) x |= 128; a.push(x); } while (v); return a; };
    for (const x of f) {
      p.push(...vi((x.fn << 3) | x.wt));
      if (x.wt === 0) p.push(...vi(x.v));
      else if (x.wt === 2) { const raw = x.text != null ? te.encode(x.text) : x.raw; p.push(...vi(raw.length), ...raw); }
      else p.push(...x.raw);
    }
    return new Uint8Array(p);
  };
  const f32 = (v) => { const r = new Uint8Array(4); new DataView(r.buffer).setFloat32(0, v, true); return r; };
  // Steam's sound: skipped for ours. PlayNotificationSound isn't one of the read-only methods.
  try {
    if (window.__paMuted !== ns) {
      const orig = Object.getPrototypeOf(ns).PlayNotificationSound;
      const ours = (e, depth = 0) => {
        if (typeof e === 'string') return e.includes('#pa=');
        if (!e || typeof e !== 'object' || depth > 4) return false;
        for (const k in e) { try { if (ours(e[k], depth + 1)) return true; } catch (err) {} }
        return false;
      };
      if (typeof orig === 'function') {
        ns.PlayNotificationSound = function (e) { if (ours(e)) { window.__paMuteHits = (window.__paMuteHits || 0) + 1; return; } return orig.apply(this, arguments); };
        window.__paMuted = ns;
      }
    }
  } catch (e) { out.mute_error = String(e); }
  out.muted = window.__paMuted === ns;
  // The message: from Steam's own test, else by hand.
  const caps = [];
  const stand = {m_nNextTestNotificationID: 1, OnNotification(id, type, bytes) { caps.push({type, bytes}); }};
  try { await ns.TestAchievement.call(stand, appid, false); } catch (e) { out.test_error = String(e); }
  for (let i = 0; i < 20 && !caps.length; i++) await sleep(100);
  let fields, type = 5;
  if (caps.length) { fields = decode(caps[0].bytes); type = caps[0].type; out.built = 'steam'; }
  else {
    fields = [{fn: 1, wt: 2, text: 'pa'}, {fn: 2, wt: 0, v: BigInt(appid || 0)}, {fn: 3, wt: 2, text: ''}, {fn: 4, wt: 2, text: ''},
              {fn: 5, wt: 2, text: ''}, {fn: 6, wt: 0, v: 1n}, {fn: 7, wt: 0, v: 0n}, {fn: 11, wt: 5, raw: f32(0)}];
    out.built = 'hand';
  }
  const field = (n) => fields.find((x) => x.fn === n);
  const set = (n, text) => { const x = field(n); if (x && x.wt === 2) x.text = text; };
  set(3, ours.title); set(4, ours.desc); set(5, ours.image);
  const t = field(7); if (t && t.wt === 0) t.v = BigInt(Math.floor(Date.now() / 1000));
  const pct = field(11);
  if (pct && pct.wt === 5) {
    if (ours.rarity == null) fields = fields.filter((x) => x !== pct);      // no rarity yet: none shown
    else pct.raw = f32(ours.rarity);
  }
  try { ns.OnNotification(900000 + Math.floor(Math.random() * 99999), type, encode(fields)); out.ok = true; }
  catch (e) { out.why = String(e); }
  return out;
})
"""

# Is Steam in a game, and is its overlay running there? (In SharedJSContext.)
STATE_JS = r"""
(() => {
  const ns = window.NotificationStore;
  if (!ns) return null;
  let in_game = false, overlay = null;
  try { in_game = !!ns.BIsUserInGame(); } catch (e) {}
  try {
    const a = ns.GetAppsWithOverlayRunning();
    overlay = a == null ? null : Array.isArray(a) ? a.length > 0 : typeof a.size === 'number' ? a.size > 0
      : typeof a === 'object' ? Object.keys(a).length > 0 : !!a;
  } catch (e) {}
  return {in_game, overlay};
})()
"""


def on_steam_deck() -> bool:
    """Game Mode on a Steam Deck (or another gamescope session): only Steam's interface and the game are shown."""
    if not sys.platform.startswith("linux"):
        return False
    env = os.environ
    return (env.get("SteamDeck") == "1" or env.get("SteamGamepadUI") == "1"
            or "gamescope" in env.get("XDG_CURRENT_DESKTOP", "").lower())


def steam_should_show(big_picture: bool, state: dict | None, deck: bool = False) -> bool:
    """Steam shows the popup only where ours can't be seen: a Steam Deck's Game Mode (where Steam shows it over the
    game too). Big Picture on Windows keeps ours."""
    if state is None:
        return False                       # no NotificationStore: this Steam can't
    return deck


def spec(payload: dict) -> dict:
    """What steam_panel.js needs to style the popup: tier, points, rarity, mode."""
    from prism.core.tiers import NAMES, rarity_of
    tier = payload.get("tier", "silver")
    r = rarity_of(payload.get("rarity"))
    s = {"t": tier, "n": NAMES.get(tier, tier).upper(), "p": payload.get("points")}
    if r:
        s.update({"r": r[0], "rl": r[1], "s": r[2], "pct": round(float(payload["rarity"]), 1)})
    if payload.get("mode"):
        s["m"] = payload["mode"]
    return s


def _png_uri(img) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def image_url(payload: dict, server: str, games_dir: Path) -> str:
    """The badge: from the website when it's one of a set's icons (Steam loads those), else drawn here."""
    icon = payload.get("icon")
    if icon:
        try:
            rel = Path(icon).resolve().relative_to(games_dir.resolve()).as_posix()
            if rel.startswith("icons/"):
                return f"{server.rstrip('/')}/{urllib.parse.quote(rel)}"
        except (ValueError, OSError):
            pass
    try:
        from prism.ui import popup
        return _png_uri(popup.badge(payload.get("tier", "silver"), payload.get("letter") or payload.get("game", "P"), 128,
                                    Path(icon) if icon else None))
    except Exception:  # noqa: BLE001
        return f"{server.rstrip('/')}/favicon.ico"


def sound_names(payload: dict) -> list[tuple[float, str]]:
    """(seconds after showing, sound) for this popup: the same sounds as the app's own popup."""
    from prism.ui import popup
    tier = payload.get("tier", "silver")
    name = tier + ("_rare" if popup.rare_sound(payload) else "")
    out = [(0.0, name)]
    if tier == "master":
        out.append((MASTER_CLOSE_AT, "master_close"))
    return out


class Router:
    """Takes each unlock popup: through Steam in a Steam Deck's Game Mode, else to `fallback` (the app's own popup). One at a time, so our sound plays when Steam's popup shows rather than while it waits."""

    def __init__(self, fallback, port: int = 8080, server: str = "https://prismachievers.com",
                 games_dir: Path | None = None, play=None):
        from prism.core import tracker
        self.fallback = fallback
        self.port = port
        self.server = server
        self.games_dir = games_dir or tracker.GAMES_DIR
        self.play = play or _play
        self.q: queue.Queue = queue.Queue()
        self.last = {}                     # what the last decision was, for the logs and tests
        threading.Thread(target=self._work, daemon=True, name="steam-popups").start()

    def submit(self, payload: dict) -> None:
        self.q.put(payload)

    def _work(self) -> None:
        while True:
            p = self.q.get()
            try:
                shown = self.show(p)
            except Exception as e:  # noqa: BLE001
                print(f"  (Steam popup failed: {e})", flush=True)
                shown = False
            if not shown:
                self.fallback(p)
            else:
                print(f"  (popup shown by Steam: {p.get('title', '')})", flush=True)
                time.sleep(STEAM_SHOWS_SECONDS)

    def show(self, payload: dict) -> bool:
        """True if Steam took the popup (and our sound played)."""
        from prism.steam.panel import Page, list_targets
        if not on_steam_deck():
            self.last = {"route": "own", "deck": False}
            return False                   # Windows and desktop Linux: always our own popup
        targets = list_targets(self.port)
        if not targets:
            return False
        shared = next((t for t in targets if t.get("title") == "SharedJSContext" and t.get("webSocketDebuggerUrl")), None)
        if not shared:
            return False
        big_picture = any((t.get("title") or "").lower() == BIG_PICTURE for t in targets)
        page = Page(shared)
        try:
            page.ws.settimeout(15)
            state = page.eval(STATE_JS)
            self.last = {"big_picture": big_picture, "state": state, "deck": on_steam_deck()}
            if not steam_should_show(big_picture, state, self.last["deck"]):
                self.last["route"] = "own"
                return False
            ours = {"title": payload.get("title", ""), "desc": _description(payload),
                    "image": image_url(payload, self.server, self.games_dir) + MARK + urllib.parse.quote(json.dumps(spec(payload), separators=(",", ":"))),
                    "rarity": payload.get("rarity")}
            res = page.eval(f"({SEND_JS})({int(payload.get('appid') or 0)}, {json.dumps(ours)})") or {}
        finally:
            page.close()
        self.last.update(route="steam" if res.get("ok") else "own", result=res)
        if not res.get("ok"):
            return False
        for at, name in sound_names(payload):
            if at:
                threading.Timer(at, self.play, args=(name,)).start()
            else:
                self.play(name)
        return True


def _description(payload: dict) -> str:
    d = payload.get("description") or ""
    if payload.get("mode") == "casual":
        return (d + " (Casual)").strip()
    if payload.get("mode") == "verified_again":
        return ("Now verified. " + d).strip()
    return d


def _play(name: str) -> None:
    try:
        from prism.ui import sounds
        sounds.play(name)
    except Exception:  # noqa: BLE001
        pass
