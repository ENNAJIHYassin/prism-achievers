# SPDX-License-Identifier: GPL-3.0-or-later
"""Developer tool: how Big Picture shows a game's achievements, so ours can look and sit the same way.

Big Picture (and the Steam Deck's Game Mode) is a different layout from the desktop Steam window: a game's page has
tabs (Activity, Your Stuff, Community, Game Info), and Your Stuff holds an "Achievements" section (a progress bar, the
latest unlock, unlocked badges, locked badges) that opens a full-screen list. This saves where that section sits in
Big Picture's page and how it is styled, to test-output/steam/bpm_<name>.json.

    python -m prism steam-bpm dump section    on a game WITH Steam achievements, Your Stuff tab, Achievements in view
    python -m prism steam-bpm dump list       after opening that game's full achievement list
    python -m prism steam-bpm dump ours       on Undertale's page (Your Stuff tab), where ours should go
    python -m prism steam-bpm input           records what the controller's presses do in Big Picture (20 s)
        --wait 10                       seconds to switch back to Big Picture first
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from prism.steam.panel import OUT, Page, list_targets  # noqa: E402

DUMP_JS = r"""
(() => {
  const out = {title: document.title, url: location.href, size: [innerWidth, innerHeight], found: {}};
  const R = (e) => { const r = e.getBoundingClientRect(); return [r.left | 0, r.top | 0, r.width | 0, r.height | 0]; };
  const desc = (e) => ({tag: e.tagName, cls: String(e.className || '').slice(0, 160), id: e.id || undefined, rect: R(e),
    kids: e.children.length, data: Object.fromEntries([...e.attributes].filter((a) => a.name.startsWith('data-') || a.name === 'role' || a.name === 'tabindex').map((a) => [a.name, a.value.slice(0, 80)]))});
  const STYLE = ['display', 'position', 'flexDirection', 'gap', 'gridTemplateColumns', 'padding', 'margin', 'width', 'height',
    'background', 'backgroundColor', 'backgroundImage', 'color', 'fontFamily', 'fontSize', 'fontWeight', 'letterSpacing',
    'textTransform', 'lineHeight', 'borderRadius', 'border', 'boxShadow', 'opacity', 'filter', 'overflow', 'transform'];
  const style = (e) => { const s = getComputedStyle(e), o = {}; for (const k of STYLE) { const v = s[k]; if (v && v !== 'none' && v !== 'normal' && v !== 'auto' && v !== '0px' && v !== 'rgba(0, 0, 0, 0)') o[k] = String(v).slice(0, 200); } return o; };
  const own = (e) => [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
  const all = [...document.querySelectorAll('body *')];
  const marks = {
    achievements_heading: (t) => /^achievements$/i.test(t), unlocked_line: (t) => /^you've unlocked/i.test(t),
    locked_label: (t) => /^locked achievements$/i.test(t), your_stuff_tab: (t) => /^your stuff$/i.test(t),
    activity_tab: (t) => /^activity$/i.test(t), players_have: (t) => /of players have this achievement/i.test(t),
    view_all: (t) => /^view (my )?achievements$/i.test(t), prism: (t) => /prism achievers/i.test(t),
    list_header: (t) => /^(unlocked|locked) achievements \(\d+\)$/i.test(t),
    list_progress: (t) => /achievements unlocked/i.test(t), unlocked_date: (t) => /^unlocked [a-z]{3} \d/i.test(t),
    global_stats: (t) => /^show global stats$/i.test(t), pin: (t) => /^pin achievements$/i.test(t),
  };
  for (const [k, test] of Object.entries(marks)) {
    const hits = all.filter((e) => test(own(e) || (e.children.length === 0 ? (e.textContent || '').trim() : '')));
    out.found[k] = hits.slice(0, 4).map((e) => ({...desc(e), text: (e.textContent || '').trim().slice(0, 80), style: style(e),
      ancestors: (() => { const a = []; for (let p = e.parentElement; p && a.length < 30; p = p.parentElement) a.push(desc(p)); return a; })()}));
  }
  // The section: the smallest ancestor of the "Achievements" heading that also holds "You've unlocked" / "Locked".
  const head = (out.found.achievements_heading[0] && all.find((e) => marks.achievements_heading(own(e))));
  let sec = null;
  if (head) for (let p = head.parentElement; p; p = p.parentElement) {
    const t = p.textContent || '';
    if (/you've unlocked/i.test(t) || /locked achievements/i.test(t)) { sec = p; break; }
  }
  if (sec) {
    out.section = {...desc(sec), style: style(sec), html: sec.outerHTML.slice(0, 60000)};
    // Every element inside, with its style (first 160): to rebuild the look in our own CSS.
    out.section_nodes = [...sec.querySelectorAll('*')].slice(0, 160).map((e) => ({...desc(e), text: own(e).slice(0, 60), style: style(e)}));
    // Where it sits: its siblings (the other sections of the tab) and the container's style.
    const box = sec.parentElement;
    out.container = {...desc(box), style: style(box), siblings: [...box.children].map((c) => ({...desc(c), text: (c.textContent || '').trim().slice(0, 60)}))};
  }
  // A full-screen list, if open: the deepest element holding the most rows ("Unlocked <date>" or rarity lines).
  const rows = (e) => ((e.textContent || '').match(/Unlocked [A-Z][a-z]{2} \d|of players have/g) || []).length;
  let best = null, n = 0;
  for (const e of all) { const k = rows(e); if (k >= 3 && k >= n) { best = e; n = k; } }
  if (best) {
    const l = best;
    out.list = {...desc(l), rows: n, style: style(l), html: l.outerHTML.slice(0, 80000),
      nodes: [...l.querySelectorAll('*')].slice(0, 250).map((e) => ({...desc(e), text: own(e).slice(0, 60), style: style(e)})),
      ancestors: (() => { const a = []; for (let p = l.parentElement; p && a.length < 30; p = p.parentElement) a.push({...desc(p), style: style(p)}); return a; })()};
    // The page around the list too (header, progress bar, toggles), from the list's top-level page panel.
    let page = l; for (let p = l.parentElement; p && p !== document.body; p = p.parentElement) { if (p.getBoundingClientRect().width >= innerWidth * 0.9) page = p; }
    out.list_page = {...desc(page), html: page.outerHTML.slice(0, 120000)};
  }
  return out;
})()
"""


# Records, for a while, every event a controller press makes in Big Picture's page (Steam turns them into
# "vgp_" events on the focused element, keys, focus moves...), what had focus each time, and what Steam's
# own code offers to hook into (its bundled modules, React on the page).
INPUT_JS = r"""
(async (ms) => {
  const log = [], t0 = performance.now();
  const d = (e) => !e || !e.tagName ? String(e) : (e.tagName + (e.id ? '#' + e.id : '') + '.' + String(e.className || '').split(' ').slice(0, 4).join('.')
    + (e.getAttribute && e.getAttribute('aria-label') ? ' [' + e.getAttribute('aria-label').slice(0, 30) + ']' : '')
    + ' "' + (e.textContent || '').trim().slice(0, 30) + '"' + (e.closest && e.closest('.at-bp') ? ' (OURS)' : ''));
  const types = new Set();
  const on = (ev) => {
    types.add(ev.type);
    if (log.length > 400) return;
    const x = {t: Math.round(performance.now() - t0), type: ev.type, target: d(ev.target), active: d(document.activeElement)};
    if (ev.detail && typeof ev.detail === 'object') { try { x.detail = JSON.parse(JSON.stringify(ev.detail, (k, v) => (v instanceof Node ? d(v) : v))); } catch (e) { x.detail = String(ev.detail); } }
    else if (ev.detail) x.detail = ev.detail;
    if (ev.key) x.key = ev.key;
    if (ev.type === 'focusin') { const r = ev.target.getBoundingClientRect(); x.rect = [r.left | 0, r.top | 0, r.width | 0, r.height | 0]; }
    log.push(x);
  };
  const names = ['vgp_onbuttondown', 'vgp_onbuttonup', 'vgp_onok', 'vgp_oncancel', 'vgp_onoptions', 'vgp_onmenu', 'vgp_ongamepadfocus',
    'vgp_ongamepadblur', 'keydown', 'keyup', 'focusin', 'focusout', 'click', 'gamepadconnected', 'wheel'];
  for (const n of names) window.addEventListener(n, on, true);
  // Anything else whose name starts with vgp_: Steam may add new ones.
  const orig = EventTarget.prototype.dispatchEvent;
  EventTarget.prototype.dispatchEvent = function (ev) { if (ev && /^vgp|gamepad|nav/i.test(ev.type) && !names.includes(ev.type)) on(ev); return orig.call(this, ev); };
  await new Promise((r) => setTimeout(r, ms));
  for (const n of names) window.removeEventListener(n, on, true);
  EventTarget.prototype.dispatchEvent = orig;
  // What there is to hook into.
  const info = {};
  info.globals = Object.keys(window).filter((k) => /webpack|react|steam|focus|nav|gamepad|SP_|DFL/i.test(k)).slice(0, 80);
  const ch = window.webpackChunksteamui;
  info.webpack = ch ? {chunks: ch.length} : null;
  const ours = document.querySelector('.at-bp');
  const col = ours && ours.parentElement;
  info.column = col ? {node: d(col), keys: Object.keys(col).filter((k) => k.startsWith('__react')), first_valve: d(col.children[1])} : null;
  if (col && col.children[1]) info.valve_section_keys = Object.keys(col.children[1]).filter((k) => k.startsWith('__react'));
  return {log, types: [...types], info};
})(__MS__)
"""


def record_input(port: int, seconds: int) -> int:
    targets = list_targets(port) or []
    bp = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl") and "big picture" in (t.get("title") or "").lower()]
    if not bp:
        print("Big Picture isn't open (no 'Steam Big Picture Mode' window).")
        return 1
    p = Page(bp[0])
    p.ws.settimeout(seconds + 15)
    print(f"Recording for {seconds} s: use the controller now.")
    res = p.eval(INPUT_JS.replace("__MS__", str(seconds * 1000)))
    p.close()
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "bpm_input.json"
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(res['log'])} events ({', '.join(res['types']) or 'none'}). Saved {path}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Save how Big Picture lays out a game's achievements.")
    ap.add_argument("cmd", choices=["dump", "input"])
    ap.add_argument("name", nargs="?", default="section")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--wait", type=int, default=10)
    ap.add_argument("--seconds", type=int, default=20)
    a = ap.parse_args(argv)
    for left in range(a.wait, 0, -1):
        print(f"\rSwitch to Big Picture now: saving in {left:2d} s ", end="", flush=True)
        time.sleep(1)
    print()
    if a.cmd == "input":
        return record_input(a.port, a.seconds)
    targets = list_targets(a.port)
    if targets is None:
        print("Steam's debugging port isn't open (python -m prism steam-panel enable, then restart Steam).")
        return 1
    pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
             and t.get("title") != "SharedJSContext"]
    results = []
    for t in pages:
        try:
            p = Page(t)
            res = p.eval(DUMP_JS)
            p.close()
        except Exception:  # noqa: BLE001
            continue
        if res and (res.get("section") or res.get("list") or any(res["found"].values())):
            res["target_title"] = t.get("title")
            results.append(res)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"bpm_{a.name}.json"
    path.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in results:
        print(f"  {r['target_title']}: section {'yes' if r.get('section') else 'no'}, list {'yes' if r.get('list') else 'no'}, "
              f"found {', '.join(k for k, v in r['found'].items() if v) or 'nothing'}")
    print(f"Saved {path}" if results else "Nothing found: is Big Picture open on a game's page?")
    return 0


if __name__ == "__main__":
    sys.exit(main())
