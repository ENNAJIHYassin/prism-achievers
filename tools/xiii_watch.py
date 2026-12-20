# SPDX-License-Identifier: GPL-3.0-or-later
"""Watches XIII - Classic while you play and prints what happens, by name: each kill (what you killed
it with, where you hit it), your deaths (and what killed you), what you carry (documents, armour,
medkits, lockpicks), your health and the difficulty. Read-only. Writes xiii_watch.json.

Run python tools/xiii_watch.py (as administrator if XIII runs as administrator) with a level loaded.
"""
from __future__ import annotations

import json
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from prism.core import memreader  # noqa: E402
from prism.readers import unreal_objects  # noqa: E402

MINUTES = 0            # 0: until you close it (Ctrl+C, the window, or quitting XIII); or run with --minutes N
TICK = 0.2
RESCAN = 1.0           # look for new pawns this often
PROPS = {              # (class, property) -> found at runtime from the game's own property objects
    "health": ("Pawn", "Health"), "killer": ("Pawn", "PawnKiller"), "hit_type": ("Pawn", "HitDamageType"),
    "bone": ("Pawn", "LastBoneHit"), "weapon": ("Pawn", "Weapon"), "baffe": ("Pawn", "BaffeCount"),
    "inventory": ("Actor", "Inventory"), "inv_next": ("Inventory", "Inventory"), "charge": ("Inventory", "Charge"),
    "drown": ("XIIIPawn", "fDrownCount"), "difficulty": ("GameInfo", "Difficulty"),
    "endgame": ("XIIIGameInfo", "XIIIEndGameType"), "armor": ("Armor", "ArmorAbsorption"),
}
OFFSET_AT = 0x34       # where a UProperty keeps its offset in this build (seen in xiii_props.json)
SUPER_AT = 0x28        # UStruct's SuperField (the parent class), right after the UObject header


def main() -> int:
    pid = memreader.find_process(["XIII.exe"])
    if not pid:
        print("XIII isn't running. Start XIII - Classic, load a level, then run this again.")
        return 1
    proc = memreader.open_process(pid, 4)
    objs = unreal_objects.Objects(proc)
    if not objs.ok:
        print("Couldn't read XIII's objects:", objs.error)
        return 1
    L = objs.layout
    u32 = objs.u32

    def rows():
        return objs.describe(objs.headers())

    everything = rows()
    classes = {n: a for a, n, c, o in everything if c == "Class"}
    names_of = {a: n for a, n, c, o in everything}
    off = {}
    for a, n, c, o in everything:
        if c.endswith("Property"):
            for k, (cls, prop) in PROPS.items():
                if o == cls and n == prop:
                    off[k] = u32(a + OFFSET_AT)
    # Each item's next item is its own Actor.Inventory: the chain uses the same field as the pawn.
    off.setdefault("inv_next", off.get("inventory"))
    missing = [k for k in PROPS if off.get(k) is None]
    print("Property offsets:", {k: hex(v) for k, v in off.items()}, "missing:", missing)
    if any(k in missing for k in ("health", "killer", "inventory", "inv_next", "weapon")):
        print("The main properties weren't found; writing what there is.")
        (HERE / "xiii_watch.json").write_text(json.dumps({"offsets": {k: hex(v) for k, v in off.items()},
                                                          "missing": missing}), encoding="utf-8")
        return 1

    def is_a(cls_addr, base="Pawn"):
        for _ in range(32):
            if not cls_addr:
                return False
            if names_of.get(cls_addr) == base:
                return True
            try:
                cls_addr = u32(cls_addr + SUPER_AT)
            except OSError:
                return False
        return False

    pawn_classes = {a for n, a in classes.items() if is_a(a)}
    print(f"{len(pawn_classes)} pawn classes, e.g. {sorted(names_of[a] for a in pawn_classes)[:12]}")

    def cname(obj):
        try:
            return names_of.get(u32(obj + L["obj_class"])) or objs.name(u32(u32(obj + L["obj_class"]) + L["obj_name"]))
        except OSError:
            return "?"

    def oname(obj):
        try:
            return objs.name(u32(obj + L["obj_name"]))
        except OSError:
            return "?"

    events, seen_dead = [], set()
    out = {"offsets": {k: hex(v) for k, v in off.items()}, "events": events, "samples": []}
    path = HERE / "xiii_watch.json"
    started = time.monotonic()

    def ev(kind, **kw):
        kw.update(kind=kind, t=round(time.monotonic() - started, 1))
        events.append(kw)
        print(f"[{kw['t']:7.1f}] {kind}: " + ", ".join(f"{k}={v}" for k, v in kw.items() if k not in ("kind", "t")))
        if kind in ("kill", "death"):      # saved right away: closing the window loses nothing
            path.write_text(json.dumps(out, indent=1), encoding="utf-8")

    pawns, last_scan, last_write = [], 0.0, 0.0
    last_inv, last_state = None, None
    minutes = float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else MINUTES
    print((f"Watching for {minutes:g} minutes." if minutes else "Watching until you close this window (or press Ctrl+C).")
          + " Play: kill with different weapons and headshots, punch, knife, "
          "get hurt, heal, pick up armour and documents, use a lockpick, drown if you can.")
    try:
        while not minutes or time.monotonic() - started < minutes * 60:
            t = time.monotonic()
            if t - last_scan > RESCAN:
                last_scan = t
                heads = objs.headers()
                pawns = [a for a, h in heads.items()
                         if int.from_bytes(h[L["obj_class"]:L["obj_class"] + 4], "little") in pawn_classes]
            player = next((p for p in pawns if cname(p) == "XIIIPlayerPawn"
                           and struct.unpack("<i", proc.read(p + off["health"], 4))[0] > 0), None)
            for p in pawns:
                try:
                    hp = struct.unpack("<i", proc.read(p + off["health"], 4))[0]
                    if hp > 0 or p in seen_dead:
                        continue
                    seen_dead.add(p)
                    killer = u32(p + off["killer"])
                    dmg = u32(p + off["hit_type"])
                    info = dict(victim=oname(p), victim_class=cname(p), damage=names_of.get(dmg) or (oname(dmg) if dmg else None),
                                bone=objs.name(u32(p + off["bone"])), killer=oname(killer) if killer else None,
                                killer_class=cname(killer) if killer else None)
                    if player and killer == player:
                        w = u32(player + off["weapon"])
                        info["your_weapon"] = cname(w) if w else None
                    ev("death" if cname(p) == "XIIIPlayerPawn" else "kill", **info)
                except (OSError, KeyError):
                    continue
            if player:
                inv, node = [], u32(player + off["inventory"])
                for _ in range(64):
                    if not node:
                        break
                    try:
                        inv.append((cname(node), struct.unpack("<i", proc.read(node + off["charge"], 4))[0]))
                        node = u32(node + off["inv_next"])
                    except OSError:
                        break
                inv.sort()
                if inv != last_inv:
                    if last_inv is not None:
                        a, b = dict(last_inv), dict(inv)
                        ev("inventory", gained={k: v for k, v in b.items() if a.get(k) != v},
                           lost=[k for k in a if k not in b])
                    last_inv = inv
                state = dict(health=struct.unpack("<i", proc.read(player + off["health"], 4))[0],
                             punches=u32(player + off["baffe"]),
                             drown=round(struct.unpack("<f", proc.read(player + off["drown"], 4))[0], 1)
                             if "drown" in off else None)
                if state != last_state:
                    if last_state and state["health"] < last_state["health"]:
                        ev("hurt", health=state["health"], was=last_state["health"])
                    last_state = state
            if t - last_write > 15:
                out["samples"].append({"t": round(t - started, 1), "state": last_state, "inventory": last_inv})
                path.write_text(json.dumps(out, indent=1), encoding="utf-8")
                last_write = t
            time.sleep(max(0.0, TICK - (time.monotonic() - t)))
    except memreader.ProcessGone:
        print("XIII closed.")
    except KeyboardInterrupt:
        print("Stopped.")
    # Difficulty, once, from the game info objects.
    for a, n, c, o in rows():
        if c == "XIIIGameInfo" and "difficulty" in off:
            out["difficulty"] = proc.read(a + off["difficulty"], 1)[0]
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"Done: {path}. Difficulty value: {out.get('difficulty')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
