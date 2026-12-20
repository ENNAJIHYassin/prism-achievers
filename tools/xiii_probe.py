# SPDX-License-Identifier: GPL-3.0-or-later
"""Watches a running XIII - Classic for a few minutes and records what the game keeps in memory, so
the remake's combat and difficulty achievements can be read by name (unreal_objects.py).

Run python tools/xiii_probe.py with a level loaded, then just play: shoot, punch, take damage, pick up
documents and armour, die once. Read-only. It writes xiii_probe.json next to the app (and keeps it
up to date every 20 seconds, so closing the window early still leaves a file).

What it records:
  * the engine layout it worked out (where objects keep their name and class)
  * every property of the classes that matter (player, controller, game info, documents, weapons...):
    each property object's first bytes, from which its offset and type are read afterwards
  * every 2 seconds: the memory of the player's pawn, controller, game info, documents and level,
    plus how long XIII.log is at that moment, so each snapshot lines up with what the log says
"""
from __future__ import annotations

import base64
import json
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from prism.core import memreader  # noqa: E402
from prism.core import tracker  # noqa: E402
from prism.readers import unreal_objects  # noqa: E402

MINUTES = 6
EVERY = 2.0
SNAP_BYTES = 0x1400
# Instances to snapshot (by class name), and classes whose properties to list.
WATCH = ("XIIIPlayerPawn", "XIIIPlayerController", "XIIIGameInfo", "XIIIDocuments", "LevelInfo",
         "XIIIPlayerReplicationInfo", "PlayerReplicationInfo", "XIIIGameReplicationInfo", "GameReplicationInfo",
         "XIIIArmor", "XIIIPlayerArmor")
CLASSES = set(WATCH) | {"Object", "Actor", "Pawn", "XIIIPawn", "Controller", "PlayerController", "GameInfo", "Info",
                        "ReplicationInfo", "Inventory", "Powerups", "Weapon", "XIIIWeapon", "Ammunition", "Pickup",
                        "XIIIPickup", "XIIIDocumentPick", "SkillDocument", "ZoneInfo", "PhysicsVolume", "DamageType",
                        "XIIIDamageType", "LevelInfo", "Armor", "XIIIArmor", "MedKit", "FullMedKit", "LockPick"}


def pack(b: bytes) -> str:
    return base64.b64encode(zlib.compress(b, 9)).decode()


def log_size() -> int | None:
    for d in tracker.candidate_save_dirs(tracker.load_game("xiii")):
        try:
            return (d / "XIII.log").stat().st_size
        except OSError:
            continue
    return None


def main() -> int:
    pid = memreader.find_process(["XIII.exe"])
    if not pid:
        print("XIII isn't running. Start XIII - Classic, load a level, then run this again.")
        return 1
    proc = memreader.open_process(pid, 4)
    print("Reading XIII's object list...")
    objs = unreal_objects.Objects(proc)
    out: dict = {"ok": objs.ok, "error": objs.error, "objects_at": hex(objs.objects_at or 0),
                 "names_at": hex(objs.names_at or 0), "layout": objs.layout,
                 "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    quick = "--props" in sys.argv          # just the classes and their properties: a few seconds
    path = HERE / ("xiii_props.json" if quick else "xiii_probe.json")
    # Raw samples, so the layout can be worked out by hand if the automatic guess failed.
    try:
        out["sample_objects"] = [[hex(a), h.hex()] for a, h in list(objs.headers().items())[:800]] \
            if objs.objects_at else []
        names = objs.table(objs.names_at)[:300] if objs.names_at else []
        out["sample_names"] = [proc.read(e, 48).hex() if e else "" for e in names]
    except OSError as e:
        out["sample_error"] = str(e)
    if not objs.ok:
        print("Couldn't work out XIII's object layout:", objs.error, "- writing what there is to", path)
        path.write_text(json.dumps(out, indent=1), encoding="utf-8")
        return 1
    heads = objs.headers()
    rows = objs.describe(heads)
    out["object_count"] = len(rows)
    by_name = {}
    for a, n, c, o in rows:
        by_name.setdefault((n, c), []).append(a)
    # Class objects we care about, and their properties (objects whose outer is that class).
    classes = {n: a for (n, c), addrs in by_name.items() for a in addrs if c == "Class" and n in CLASSES}
    out["classes"] = {n: {"at": hex(a), "raw": pack(proc.read(a, 0x100))} for n, a in classes.items()}
    props = []
    for a, n, c, o in rows:
        if c.endswith("Property") and o in classes:
            try:
                props.append({"class": o, "name": n, "type": c, "at": hex(a), "raw": proc.read(a, 0x60).hex()})
            except OSError:
                pass
    out["properties"] = props
    print(f"  {len(rows):,} objects, {len(classes)} classes of interest, {len(props)} properties.")
    if quick:
        path.write_text(json.dumps(out), encoding="utf-8")
        print(f"Done: {path}")
        return 0
    out["snapshots"] = []
    watch_classes = {a for n, a in classes.items() if n in WATCH}
    cls_off = objs.layout["obj_class"]
    end = time.monotonic() + MINUTES * 60
    last_write = 0.0
    print(f"Recording for {MINUTES} minutes. Play now: shoot, punch, get hurt, pick things up, die once.")
    try:
        while time.monotonic() < end:
            t = time.monotonic()
            snap = {"t": round(t, 1), "log": log_size(), "objects": {}}
            for addr in objs.table(objs.objects_at):
                if not addr:
                    continue
                try:
                    head = proc.read(addr, unreal_objects.HEADER)
                except OSError:
                    continue
                c = int.from_bytes(head[cls_off:cls_off + 4], "little")
                if c in watch_classes:
                    cname = next(n for n, a in classes.items() if a == c)
                    for size in (SNAP_BYTES, 0x800, 0x400):      # shorter if the object ends a memory page
                        try:
                            snap["objects"][hex(addr)] = {"class": cname, "raw": pack(proc.read(addr, size))}
                            break
                        except OSError:
                            continue
            out["snapshots"].append(snap)
            left = int(end - time.monotonic())
            print(f"\r  {len(out['snapshots'])} snapshots, {left // 60}:{left % 60:02d} left   ", end="", flush=True)
            if t - last_write > 20:
                path.write_text(json.dumps(out), encoding="utf-8")
                last_write = t
            time.sleep(max(0.0, EVERY - (time.monotonic() - t)))
    except memreader.ProcessGone:
        print("\nXIII closed.")
    except KeyboardInterrupt:
        print("\nStopped.")
    path.write_text(json.dumps(out), encoding="utf-8")
    print(f"\nDone: {path} ({path.stat().st_size // 1024} KB). You can close XIII now.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
