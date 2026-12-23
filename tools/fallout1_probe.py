# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks the live Fallout 1 reader on a running game and writes what it sees to fallout1_probe.json.

Run with Fallout open and a game loaded (python tools/fallout1_probe.py). Read-only. Variable names are
read from your own MASTER.DAT (data\\vault13.gam), nothing of the game is copied into the repo.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path, PureWindowsPath

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from prism.readers import fallout1_live as L  # noqa: E402
from prism.readers import fallout_dat  # noqa: E402
from prism.core import memreader  # noqa: E402

EXES = ["falloutwHR.exe", "FALLOUTW.EXE", "falloutw.exe"]


def gvar_names(game_dir: Path) -> list[str]:
    try:
        text = fallout_dat.Dat(game_dir / "MASTER.DAT").read("DATA\\VAULT13.GAM").decode("latin-1")
    except Exception:
        return []
    return [m.group(1) for m in re.finditer(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:=", text, re.M)]


def main() -> int:
    out: dict = {}
    pid = memreader.find_process(EXES)
    if not pid:
        print("Fallout isn't running. Start it, load a game, then run this again.")
        return 1
    proc = memreader.open_process(pid, 4)
    e = L.Engine(proc)
    out["build"] = e.build
    exe = next((p for p in (proc.module_path(n) for n in EXES) if p), None)
    out["exe"] = PureWindowsPath(exe).name if exe else None   # never the full path: it can hold the user's name
    if not e.ok:
        out["note"] = "Unknown build: please open an issue with this file."
    else:
        out["in_game"] = e.in_game()
        out["day"] = e.day()
        out["game_time"] = e.game_time()
        out["difficulty"] = e.difficulty()
        out["map"] = e.map_name()
        out["pc_stats"] = e.pc_stats()
        out["kills"] = {k: v for k, v in e.kills().items() if v}
        vals = e.gvars()
        names = gvar_names(Path(exe).parent) if exe else []
        out["gvar_count"] = len(vals)
        out["gvars_nonzero"] = {f"{i} {names[i] if i < len(names) else ''}".strip(): v
                                for i, v in enumerate(vals) if v}
    proc.close()
    path = HERE / "fallout1_probe.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
