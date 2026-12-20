# SPDX-License-Identifier: GPL-3.0-or-later
"""Show our achievements inside the Steam client, on a game's library page.

How it works (the same way Decky Loader and Millennium add things to Steam):
  1. Steam's interface is a web page (Chromium Embedded Framework). With the file
     ".cef-enable-remote-debugging" in the Steam folder, Steam opens a local-only debugging
     port (127.0.0.1:8080) after a restart.
  2. This program connects to that port, adds a small script (steam_panel.js) to Steam's
     windows, and keeps it fed with our achievements and your unlocks.
  3. On a game's page that has a set here (Undertale for now), the script draws an
     "Achievements" panel like Steam's own, plus a full list when you click it.

It only changes what Steam shows on your screen: nothing is written to Steam, to your
account, or to any game. Turn it off with:  python -m prism steam-panel disable  (then restart Steam).

Commands:
  python -m prism steam-panel run       enable if needed, then keep the panel in Steam (default)
  python -m prism steam-panel dump      save how Steam's windows are laid out to test-output/steam/
  python -m prism steam-panel enable    create the flag file (restart Steam afterwards)
  python -m prism steam-panel disable   remove the flag file (restart Steam afterwards)
"""
from __future__ import annotations

import argparse
import base64
import io
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from prism import paths  # noqa: E402
from prism.core import progress
from prism.core import tags
from prism.core import tracker  # noqa: E402
from prism.core.tiers import NAMES as TIER_NAMES  # noqa: E402

FLAG = ".cef-enable-remote-debugging"
JS_FILE = Path(__file__).resolve().parent / "panel.js"     # packaging/build_app.bat bundles it beside this module
OUT = paths.WORK / "steam"


# ---------------------------------------------------------------- Steam folder & flag

def steam_dir() -> Path | None:
    if os.environ.get("STEAM_DIR"):
        return Path(os.environ["STEAM_DIR"])
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                return Path(winreg.QueryValueEx(k, "SteamPath")[0])
        except OSError:
            p = Path(r"C:\Program Files (x86)\Steam")
            return p if p.exists() else None
    for p in (Path.home() / ".steam" / "steam", Path.home() / ".local" / "share" / "Steam"):
        if p.exists():
            return p
    return None


def is_enabled() -> bool:
    d = steam_dir()
    return bool(d and (d / FLAG).exists())


def enable() -> bool:
    d = steam_dir()
    if not d:
        print("Couldn't find your Steam folder. Set STEAM_DIR to it and try again.")
        return False
    (d / FLAG).write_text("", encoding="utf-8")
    print(f"Created {d / FLAG}")
    print("Now restart Steam (Steam menu > Exit, then open it again) so it picks this up.")
    return True


def disable() -> None:
    d = steam_dir()
    if d and (d / FLAG).exists():
        (d / FLAG).unlink()
        print(f"Removed {d / FLAG}. Restart Steam to close the debugging port.")
    else:
        print("Already off.")


# ---------------------------------------------------------------- talking to Steam

def list_targets(port: int) -> list[dict] | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def page_targets(targets: list[dict]) -> list[dict]:
    """Steam's visible windows. SharedJSContext runs Steam's code but shows nothing itself."""
    return [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
            and t.get("title") != "SharedJSContext"]



class Page:
    """One Steam window, over the Chrome DevTools Protocol."""

    def __init__(self, target: dict):
        import websocket  # pip install websocket-client
        self.id = target["id"]
        self.title = target.get("title", "")
        # No Origin header: recent Chromium refuses DevTools connections from web origins.
        self.ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=5,
                                              suppress_origin=True)
        self.n = 0

    def eval(self, expr: str):
        self.n += 1
        msg_id = self.n
        self.ws.send(json.dumps({"id": msg_id, "method": "Runtime.evaluate",
                                 "params": {"expression": expr, "returnByValue": True,
                                            "awaitPromise": True}}))
        while True:
            reply = json.loads(self.ws.recv())
            if reply.get("id") == msg_id:
                res = reply.get("result", {})
                if "exceptionDetails" in res:
                    raise RuntimeError(res["exceptionDetails"].get("text", "script error"))
                return res.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------- our data

_icon_cache: dict[str, str] = {}


def icon_uri(path: Path, size: int = 64) -> str | None:
    key = f"{path}:{size}"
    if key in _icon_cache:
        return _icon_cache[key]
    try:
        from PIL import Image
        img = Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        uri = None
    _icon_cache[key] = uri
    return uri


def game_data(game_id: str) -> dict:
    from prism.core import modes
    game = tracker.load_game(game_id)
    unlocks = tracker.load_unlocks(game_id)
    for aid in modes.server_casual(tracker.data_dir(), game_id):      # made Casual by the website
        if aid in unlocks:
            unlocks[aid] = {**unlocks[aid], "casual": True}
    items = []
    for a in game["achievements"]:
        if a["id"].startswith("test_"):
            continue                      # developer-only achievements stay out of Steam
        got = unlocks.get(a["id"])
        items.append({
            "id": a["id"], "title": a["title"], "description": a.get("description", ""),
            "tier": a["tier"], "tier_name": TIER_NAMES[a["tier"]], "points": a["points"],
            "icon": icon_uri(tracker.GAMES_DIR / a["icon"]) if a.get("icon") else None,
            "unlocked_at": got["unlocked_at"] if got else None,
            "casual": bool(got and got.get("casual")),
            "rarity": a.get("rarity_pct"),
            "type": a.get("type"), "group": progress.group_of(a), "tags": tags.of(a),
        })
    return {"appid": str(game.get("steam_appid") or ""), "name": game["name"], "items": items,
            "credit": game.get("art_credit"),
            "progress": progress.status(game, unlocks)}


def all_games() -> list[str]:
    ids = []
    for p in sorted(tracker.GAMES_DIR.glob("*.json")):
        if p.name.endswith((".counters.json", ".unlocks.json")):
            continue
        try:
            g = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if g.get("dev") and not os.environ.get("ACHIEVEMENT_TRACKER_DEV"):
            continue                       # developer sets (unfinished, or the demo)
        if g.get("steam_appid") and g.get("achievements"):
            ids.append(g["id"])
    return ids


def unlock_stamp(game_ids: list[str]) -> tuple:
    out = []
    for gid in game_ids:
        for p in (tracker.unlocks_path(gid), tracker.data_dir() / f"{gid}.casual.json"):
            out.append(p.stat().st_mtime if p.exists() else 0)
    return tuple(out)


# ---------------------------------------------------------------- dump (for adjusting the layout)

DUMP_JS = r"""
(() => {
  const W = innerWidth, H = innerHeight, out = {title: document.title, url: location.href,
    size: [W, H], images: [], texts: [], tree: []};
  for (const im of document.images) {
    const r = im.getBoundingClientRect();
    if (r.width * r.height < 100) continue;
    out.images.push({src: (im.currentSrc || im.src || '').slice(0, 200),
      rect: [r.left|0, r.top|0, r.width|0, r.height|0], cls: String(im.className).slice(0, 120)});
    if (out.images.length >= 60) break;
  }
  for (const e of document.querySelectorAll('div,span,h1,h2,h3,h4,button,a')) {
    if (e.children.length > 1) continue;
    const t = (e.textContent || '').trim();
    if (!t || t.length > 40) continue;
    const r = e.getBoundingClientRect();
    if (!r.width) continue;
    out.texts.push({t, tag: e.tagName, cls: String(e.className).slice(0, 120),
      rect: [r.left|0, r.top|0, r.width|0, r.height|0]});
    if (out.texts.length >= 400) break;
  }
  let n = 0;
  const walk = (el, d) => {
    if (n > 1500 || d > 14) return;
    const r = el.getBoundingClientRect();
    if (r.width < 40 || r.height < 10) return;
    n++;
    out.tree.push({d, tag: el.tagName, cls: String(el.className).slice(0, 100),
      rect: [r.left|0, r.top|0, r.width|0, r.height|0], kids: el.children.length});
    for (const c of el.children) walk(c, d + 1);
  };
  if (document.body) walk(document.body, 0);
  return out;
})()
"""


def dump(port: int) -> int:
    targets = list_targets(port)
    if targets is None:
        print("Steam's debugging port isn't open. Run 'enable', restart Steam, and try again.")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "targets.json").write_text(json.dumps(targets, indent=2), encoding="utf-8")
    saved = 0
    for i, t in enumerate(page_targets(targets)):
        try:
            p = Page(t)
            data = p.eval(DUMP_JS)
            p.close()
        except Exception as e:  # noqa: BLE001
            data = {"error": str(e), "title": t.get("title")}
        (OUT / f"window_{i}.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
        saved += 1
    print(f"Saved {saved} window layout(s) to {OUT}")
    return 0


# Takes an older panel out of a page before ours goes in. Copies from before the version stamp have no
# remove(), and the new script won't load while one is there (it returns if window.__atPanel exists),
# so the old one kept drawing our new data with its old look (no three-step bar, no status chip).
# For those: give it empty data (its timer then stops at the missing game and draws nothing), take
# its elements out of the page, and free the name for the new copy.
SWAP_OLD = """(function () {
  const p = window.__atPanel;
  if (!p) return;
  if (p.remove) { p.remove(); return; }
  try { p.setData({}); } catch (e) {}
  document.querySelectorAll('.at-section, .at-modal, .at-tip').forEach((e) => e.remove());
  const st = document.getElementById('at-style');
  if (st) st.remove();
  delete window.__atPanel;
})()"""


# ---------------------------------------------------------------- run

def run(port: int, once: bool = False, max_seconds: float | None = None, stop=None) -> int:
    if not is_enabled() and not os.environ.get("STEAM_PANEL_SKIP_FLAG"):
        if not enable():
            return 1
    raw = JS_FILE.read_text(encoding="utf-8")
    version = hashlib.sha256(raw.encode()).hexdigest()[:12]
    js = raw.replace("__AT_VERSION__", version)
    current = f"!!window.__atPanel && window.__atPanel.version === {json.dumps(version)}"
    game_ids = all_games()
    print(f"Games with a set and a Steam app id: {', '.join(game_ids) or 'none'}")
    pages: dict[str, Page] = {}
    stamp, payload = None, None
    told_waiting = False
    dumped = False
    seen: dict[str, float] = {}
    started = time.monotonic()
    while True:
        targets = list_targets(port)
        if targets is None:
            if not told_waiting:
                print("Waiting for Steam (restart it if you just enabled this)...", flush=True)
                told_waiting = True
        else:
            if told_waiting or not pages:
                print("Connected to Steam.", flush=True)
                told_waiting = False
            # A layout snapshot, once a real Steam window (not its background process) has been
            # open for 10 s, so the panel can be placed better. See test-output/steam/. Dev only: the
            # installed app never does this (the snapshot holds on-screen text such as friends' names).
            now = time.monotonic()
            for t in page_targets(targets):
                seen.setdefault(t["id"], now)
            ready = [t for t in page_targets(targets) if "steamloopback.host" not in t.get("title", "")
                     and now - seen[t["id"]] > 10]
            if ready and not dumped and not getattr(sys, "frozen", False) and not os.environ.get("STEAM_PANEL_NO_DUMP"):
                dump(port)
                dumped = True
            new_stamp = unlock_stamp(game_ids)
            if new_stamp != stamp:
                stamp = new_stamp
                payload = json.dumps({g["appid"]: g for g in (game_data(gid) for gid in game_ids)})
                for p in pages.values():
                    p.pushed = False
            live = {t["id"]: t for t in page_targets(targets)}
            for tid in list(pages):
                if tid not in live:
                    pages.pop(tid).close()
            for tid, t in live.items():
                try:
                    p = pages.get(tid)
                    if p is None:
                        p = pages[tid] = Page(t)
                        p.pushed = False
                    if not p.eval(current):
                        # Not there, or an older copy from before an app update: swap it for this one.
                        p.eval(SWAP_OLD)
                        p.eval(js)
                        p.pushed = False
                    if not p.pushed:
                        p.eval(f"window.__atPanel.setData({payload})")
                        p.pushed = True
                    else:
                        p.eval("window.__atPanel.ping()")
                except Exception:  # noqa: BLE001  (window closed or reloading: retry next round)
                    old = pages.pop(tid, None)
                    if old:
                        old.close()
        if once or (max_seconds and time.monotonic() - started > max_seconds):
            break
        if stop is not None:
            if stop.wait(2):
                break
        else:
            time.sleep(2)
    # Stopping (the app quit or the panel was turned off): take the panel out of Steam's pages.
    for p in pages.values():
        try:
            p.eval("window.__atPanel && window.__atPanel.remove()")
        except Exception:  # noqa: BLE001  (Steam already closed the window)
            pass
        p.close()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Our achievements inside the Steam client.")
    ap.add_argument("command", nargs="?", default="run", choices=["run", "dump", "enable", "disable"])
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--once", action="store_true", help="inject once and exit (for tests)")
    args = ap.parse_args(argv)
    if args.command == "enable":
        return 0 if enable() else 1
    if args.command == "disable":
        disable()
        return 0
    if args.command == "dump":
        return dump(args.port)
    print("Showing your achievements in Steam. Leave this window open; close it to stop.")
    return run(args.port, once=args.once)


if __name__ == "__main__":
    sys.exit(main())
