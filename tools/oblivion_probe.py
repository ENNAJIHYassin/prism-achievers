# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks the live Oblivion reader on a running game and writes what it sees to oblivion_probe.json.

Run with Oblivion open and a save loaded (python tools/oblivion_probe.py). Read-only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from prism.core import memreader  # noqa: E402
from prism.readers import oblivion_live as L  # noqa: E402
from prism.core import tracker  # noqa: E402


def main() -> int:
    out: dict = {}
    pid = memreader.find_process(["Oblivion.exe"])
    out["pid"] = pid
    if not pid:
        print("Oblivion isn't running. Start it, load a save, then run this again.")
        return 1
    proc = memreader.open_process(pid, 4)
    e = L.Engine(proc)
    out["build_ok"] = e.ok
    out["signature"] = proc.read(L.LOOKUP_FORM_BY_ID, len(L.SIGNATURE)).hex(" ")
    count, buckets = e._u32(L.FORM_MAP + 4), e._u32(L.FORM_MAP + 8)
    out["form_table"] = {"buckets": count, "at": hex(buckets)}
    # Where does the player's form really sit? Confirms the hash (formID % bucket count).
    found = None
    for b in range(min(count, 1 << 20)):
        entry = e._u32(buckets + 4 * b)
        for _ in range(64):
            if not entry:
                break
            if e._u32(entry + 4) == L.PLAYER_BASE:
                found = b
                break
            entry = e._u32(entry)
        if found is not None:
            break
    out["player_bucket"] = {"found": found, "expected": L.PLAYER_BASE % count if count else None}
    game = tracker.load_game("oblivion")
    got, missing = {}, []
    for name, f in game["fields"].items():
        if "oblivion" in f:
            v = e.read(f["oblivion"])
            if v is None:
                missing.append(name)
            elif v:
                got[name] = v
    out["values"] = got
    out["not_found"] = missing[:20]
    out["not_found_count"] = len(missing)
    proc.close()
    path = HERE / "oblivion_probe.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    print(f"\nSaved to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
