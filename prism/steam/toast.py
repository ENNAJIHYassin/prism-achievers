# SPDX-License-Identifier: GPL-3.0-or-later
"""Developer test: can Steam itself show our unlock popups? (Big Picture, Steam Deck Game Mode)

Our popups are our own little windows. In Big Picture and in the Steam Deck's Game Mode only the game and Steam's
own interface are on screen, so the popups have to come from Steam. Steam's interface keeps every notification in
one place (NotificationStore, in its SharedJSContext page), the same place its achievement toasts come from. Over
the same debugging port the Steam panel uses (steam_panel.py enable), this asks Steam to show a toast.

    python -m prism steam-toast probe     Steam shows its own test achievement toast; what it's made of is saved to
                                    test-output/steam/toast_probe.json.
    python -m prism steam-toast send      shows a Prism Achievers toast through Steam, built from Steam's own test one.
        --title "..." --desc "..." --icon https://...     what it says (defaults: a test text, an Undertale badge)
        --rarity 12.5               the share of players shown under it
        --appid 391540              the game the toast belongs to (one without Steam achievements, so Steam's
                                    test makes one up for us to fill in)
    --wait 10                       wait that many seconds first (time to switch to Big Picture or a game)

Try it in Big Picture (View > Big Picture Mode), first on the library, then with a game running: the toast should
show over the game. Nothing is written to Steam, your account or a game; it only shows on your screen.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from prism.steam.panel import OUT, Page, is_enabled, list_targets  # noqa: E402

# Runs in Steam's SharedJSContext, where NotificationStore lives (see the comment inside).
TOAST_JS = r"""
(async (mode, appid, ours) => {
  const out = {mode, steps: []};
  const ns = window.NotificationStore;
  out.has_store = !!ns;
  if (!ns) return out;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // Steam's TestAchievement builds an achievement notification (a protobuf message: achievement_id, appid, name,
  // description, image_url, achieved, rtime_unlocked, ... global_achieved_pct) and hands its bytes to
  // OnNotification(id, 5, bytes), the same way real achievement toasts arrive from Steam. For a game without Steam
  // achievements (Undertale) it makes one up: "won a race" / "You placed 1st!". We take those bytes, put our text,
  // badge and time in the same fields, and hand them to OnNotification ourselves.
  const td = new TextDecoder('utf-8', {fatal: true}), te = new TextEncoder();
  const decode = (buf) => {
    const b = buf instanceof Uint8Array ? buf : new Uint8Array(buf), out = [];
    let i = 0;
    const varint = () => { let r = 0n, s = 0n; for (;;) { const x = b[i++]; r |= BigInt(x & 127) << s; s += 7n; if (!(x & 128)) return r; } };
    while (i < b.length) {
      const key = Number(varint()), fn = key >> 3, wt = key & 7;
      if (wt === 0) out.push({fn, wt, v: varint()});
      else if (wt === 2) { const n = Number(varint()); const raw = b.slice(i, i + n); i += n;
        let text = null; try { text = td.decode(raw); } catch (e) {}
        out.push({fn, wt, raw, text}); }
      else if (wt === 5) { out.push({fn, wt, raw: b.slice(i, i + 4)}); i += 4; }
      else if (wt === 1) { out.push({fn, wt, raw: b.slice(i, i + 8)}); i += 8; }
      else throw new Error('wire type ' + wt);
    }
    return out;
  };
  const encode = (fields) => {
    const parts = [];
    const varint = (v) => { v = BigInt(v); const a = []; do { let x = Number(v & 127n); v >>= 7n; if (v) x |= 128; a.push(x); } while (v); return a; };
    for (const f of fields) {
      parts.push(...varint((f.fn << 3) | f.wt));
      if (f.wt === 0) parts.push(...varint(f.v));
      else if (f.wt === 2) { const raw = f.text !== null && f.text !== undefined ? te.encode(f.text) : f.raw; parts.push(...varint(raw.length), ...raw); }
      else parts.push(...f.raw);
    }
    return new Uint8Array(parts);
  };
  const show = (fields) => fields.map((f) => ({field: f.fn, wire: f.wt,
    value: f.wt === 0 ? String(f.v) : f.wt === 2 ? (f.text ?? '(bytes ' + f.raw.length + ')')
      : f.wt === 5 ? new DataView(f.raw.buffer, f.raw.byteOffset, 4).getFloat32(0, true) : '(8 bytes)'}));
  // Run Steam's TestAchievement against a stand-in for the store, whose OnNotification is ours: Steam's own one
  // can't be replaced (the store's methods are read-only), but TestAchievement only uses this.OnNotification and
  // this.m_nNextTestNotificationID, so on the stand-in it hands the bytes to us. Probe passes them on to Steam.
  const capture = async (passThrough) => {
    const orig = ns.OnNotification, caps = [];
    const stand = {m_nNextTestNotificationID: ns.m_nNextTestNotificationID || 1,
      OnNotification(id, type, bytes) { caps.push({id, type, bytes}); if (passThrough) orig.call(ns, id, type, bytes); }};
    let error = null;
    try { await ns.TestAchievement.call(stand, appid, false); } catch (e) { error = String(e); }
    for (let i = 0; i < 30 && !caps.length; i++) await sleep(100);
    return {caps, error, orig};
  };
  // If that ever stops working, the same message built by hand (CClientNotificationAchievement's fields:
  // 1 achievement_id, 2 appid, 3 name, 4 description, 5 image_url, 6 achieved, 7 rtime_unlocked, 11 global_achieved_pct).
  const handMade = () => [
    {fn: 1, wt: 2, text: 'prism-test'}, {fn: 2, wt: 0, v: BigInt(appid)}, {fn: 3, wt: 2, text: 'won a race'},
    {fn: 4, wt: 2, text: 'You placed 1st!'}, {fn: 5, wt: 2, text: 'https://x/'}, {fn: 6, wt: 0, v: 1n},
    {fn: 7, wt: 0, v: 1622670460n}, {fn: 11, wt: 5, raw: (() => { const r = new Uint8Array(4); new DataView(r.buffer).setFloat32(0, 10, true); return r; })()}];
  try { const dsc = Object.getOwnPropertyDescriptor(ns, 'OnNotification') || Object.getOwnPropertyDescriptor(Object.getPrototypeOf(ns), 'OnNotification');
        out.on_notification = dsc ? {writable: dsc.writable, own: !!Object.getOwnPropertyDescriptor(ns, 'OnNotification')} : null; } catch (e) {}
  // Can Steam's notification sound be swapped for ours? (Its store methods can't be assigned; maybe redefined.)
  out.sound_methods = {};
  for (const k of ['PlayNotificationSound', 'ChooseSound']) {
    try { const own = Object.getOwnPropertyDescriptor(ns, k), dsc = own || Object.getOwnPropertyDescriptor(Object.getPrototypeOf(ns), k);
          out.sound_methods[k] = dsc ? {own: !!own, writable: dsc.writable, configurable: dsc.configurable, src: String(dsc.value).slice(0, 1500)} : null; }
    catch (e) { out.sound_methods[k] = String(e); }
  }
  try { out.in_game = ns.BIsUserInGame(); } catch (e) { out.in_game = String(e); }
  if (mode === 'probe') {
    const {caps, error} = await capture(true);
    out.steps.push({name: 'TestAchievement', error, captured: caps.length,
      notifications: caps.map((c) => ({id: c.id, type: c.type, fields: show(decode(c.bytes))}))});
    return out;
  }
  const {caps, error, orig} = await capture(false);
  out.steps.push({name: 'TestAchievement', error, captured: caps.length});
  const c = caps[0] || {type: 5, bytes: new Uint8Array(0), hand: true};
  const fields = caps[0] ? decode(c.bytes) : handMade(), texts = fields.filter((f) => f.wt === 2 && f.text !== null);
  out.built = c.hand ? 'by hand' : 'from Steam\'s test';
  const put = [];
  const byText = (t) => texts.find((f) => f.text === t);
  const name = byText('won a race') || texts[1], desc = byText('You placed 1st!') || texts[2];
  // Steam's test gives a path inside its own client (/clientassets/achievements/<app>/<file>.jpg); ours is a full address.
  const image = texts.find((f) => f.fn === 5) || texts.find((f) => /^(https?:|\/)/.test(f.text));
  if (name) { name.text = ours.title; put.push('name=' + name.fn); }
  if (desc) { desc.text = ours.desc; put.push('description=' + desc.fn); }
  if (image && ours.icon) { image.text = ours.icon; put.push('image=' + image.fn); }
  const when = fields.find((f) => f.wt === 0 && f.v === 1622670460n);
  if (when) { when.v = BigInt(Math.floor(Date.now() / 1000)); put.push('time=' + when.fn); }
  const pct = fields.find((f) => f.wt === 5 && Math.abs(new DataView(f.raw.buffer, f.raw.byteOffset, 4).getFloat32(0, true) - 10) < 1e-6);
  if (pct && ours.rarity !== null && ours.rarity !== undefined) {
    const r = new Uint8Array(4); new DataView(r.buffer).setFloat32(0, ours.rarity, true); pct.raw = r; put.push('rarity=' + pct.fn); }
  const bytes = encode(fields);
  let sendError = null;
  try { orig.call(ns, 900000 + Math.floor(Math.random() * 99999), c.type, c.bytes instanceof ArrayBuffer ? bytes.buffer : bytes); }
  catch (e) { sendError = String(e); }
  out.steps.push({name: 'send', error, set: put, send_error: sendError, fields: show(fields)});
  return out;
})
"""


# Finds the popup on screen: in every Steam window, the element showing our title, with its surroundings and
# styles, so we can restyle it (rarity colours, the Master animation) and play our own sound there.
FIND_JS = r"""
((title) => {
  const hits = [...document.querySelectorAll('body *')].filter((e) => e.children.length === 0 && (e.textContent || '').trim() === title);
  if (!hits.length) return null;
  const STYLE = ['display', 'position', 'width', 'height', 'padding', 'margin', 'background', 'backgroundColor', 'backgroundImage',
    'color', 'fontFamily', 'fontSize', 'fontWeight', 'borderRadius', 'border', 'boxShadow', 'animation', 'transform', 'opacity', 'overflow'];
  const st = (e) => { const c = getComputedStyle(e), o = {}; for (const k of STYLE) { const v = c[k]; if (v && v !== 'none' && v !== 'normal' && v !== '0px' && v !== 'rgba(0, 0, 0, 0)') o[k] = String(v).slice(0, 160); } return o; };
  const R = (e) => { const r = e.getBoundingClientRect(); return [r.left | 0, r.top | 0, r.width | 0, r.height | 0]; };
  const h = hits[0];
  let box = h; for (let p = h.parentElement; p && p !== document.body; p = p.parentElement) { const r = p.getBoundingClientRect(); if (r.width > 700 || r.height > 400) break; box = p; }
  return {title: document.title, url: location.href.slice(0, 200), size: [innerWidth, innerHeight], rect: R(box),
    html: box.outerHTML.slice(0, 30000),
    nodes: [box, ...box.querySelectorAll('*')].slice(0, 80).map((e) => ({tag: e.tagName, cls: String(e.className || '').slice(0, 120), rect: R(e),
      text: [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim().slice(0, 50), style: st(e)})),
    ancestors: (() => { const a = []; for (let p = box.parentElement; p && a.length < 15; p = p.parentElement) a.push({tag: p.tagName, cls: String(p.className || '').slice(0, 120), rect: R(p)}); return a; })(),
    audio: [...document.querySelectorAll('audio')].map((x) => x.src).slice(0, 5)};
})
"""


def find_popup(port: int, title: str) -> list:
    found = []
    for t in list_targets(port) or []:
        if not t.get("webSocketDebuggerUrl") or t.get("type") not in ("page", "iframe", "other"):
            continue
        try:
            p = Page(t)
            r = p.eval(f"({FIND_JS})({json.dumps(title)})")
            p.close()
        except Exception:  # noqa: BLE001
            continue
        if r:
            r["target_title"] = t.get("title")
            found.append(r)
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Test: Steam shows our unlock popups (Big Picture / Game Mode).")
    ap.add_argument("mode", choices=["probe", "send"])
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--appid", type=int, default=391540)
    ap.add_argument("--title", default="Prism Achievers")
    ap.add_argument("--desc", default="If you can read this, Steam can show our unlocks.")
    ap.add_argument("--icon", default="https://prismachievers.com/icons/undertale/spare_toriel.png")
    ap.add_argument("--rarity", type=float, default=None, help="the share of players shown (e.g. 12.5)")
    ap.add_argument("--wait", type=int, default=10, help="seconds to wait first (to switch to Big Picture)")
    a = ap.parse_args(argv)
    for left in range(a.wait, 0, -1):
        print(f"\rSwitch to Big Picture (or your game) now: starting in {left:2d} s ", end="", flush=True)
        time.sleep(1)
    if a.wait:
        print()
    targets = list_targets(a.port)
    if targets is None:
        print("Steam's debugging port isn't open." + ("" if is_enabled() else
              " Run: python -m prism steam-panel enable, then restart Steam."))
        return 1
    shared = next((t for t in targets if t.get("title") == "SharedJSContext" and t.get("webSocketDebuggerUrl")), None)
    if not shared:
        print("Found Steam, but not its SharedJSContext page. Is Steam fully started?")
        return 1
    page = Page(shared)
    page.ws.settimeout(60)
    ours = {"title": a.title, "desc": a.desc, "icon": a.icon, "rarity": a.rarity}
    print("Probing: Steam shows its own test achievement toast..." if a.mode == "probe"
          else "Sending a Prism Achievers toast through Steam...")
    try:
        res = page.eval(f"({TOAST_JS})({json.dumps(a.mode)}, {a.appid}, {json.dumps(ours)})")
    finally:
        page.close()
    if a.mode == "send" and res:
        # Look for it on screen a few times while it shows (it slides in, stays a few seconds).
        for _ in range(4):
            time.sleep(0.8)
            seen = find_popup(a.port, a.title)
            if seen:
                res["on_screen"] = seen
                break
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"toast_{a.mode}.json"
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    if not res or not res.get("has_store"):
        print("Steam's NotificationStore isn't there: this Steam version keeps notifications elsewhere.")
    else:
        for s in res.get("steps", []):
            if s.get("error") or s.get("send_error"):
                print(f"  {s['name']}: error {s.get('error') or s.get('send_error')}")
            elif s["name"] == "send":
                print(f"  sent, with our {', '.join(x.split('=')[0] for x in s['set']) or 'nothing (fields not found)'}")
            else:
                print(f"  {s['name']}: captured {s['captured']} notification(s)")
    if a.mode == "send":
        seen = res.get("on_screen") if res else None
        print(f"  found on screen in: {', '.join(repr(x['target_title']) for x in seen)}" if seen
              else "  not found in any Steam window's page")
    print(f"Saved {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
