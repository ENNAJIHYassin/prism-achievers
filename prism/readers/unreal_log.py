# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads an Unreal Engine 2 game's own log (XIII: System/XIII.log) as tracker fields.

The engine writes the log while it runs: every map it loads, every level-end travel, and XIII's
scripts add their objectives, checkpoints and deaths. Nothing to install and no memory reading:

    Log: Log file open, 06/19/25 00:10:29              a new game session (the file starts over)
    Log: Level is Level Sanc03.MyLevel                  now playing that map
    ScriptLog: Goal number 1 validated.                 objective 1 of the current map done
    ScriptLog: Killed Plage01.XIIIPlayerController4 Plage01.IAController6
                                                        killer, then victim: the player killed someone
                                                        (a player controller second: the player died)
    ScriptLog: ProcessServerTravel: bateau01.unr        the current map was finished: on to the next
    Log: 1795057.6ms Unloading: Package XIDInterf       engine clock (ms since start), on loads

Fields (flat(), like a save file's):
    "session"                 when the game was started (the log's first line)
    "map"                     the map being played, e.g. "sanc03" (lower case)
    "done:<map>"              1 once that map was finished this session
    "goal:<map>:<n>"          1 once that objective was done this session
    "secs:<map>"              seconds the last finished run of that map took (engine clock)
    "deaths"                  player deaths this session (the set adds sessions up: a counter)
    "kills"                   enemies the player killed this session
    "kills:<map>"             enemies the player killed in the current run of that map
    "credits"                 1 once the ending credits played this session
"""
from __future__ import annotations

import re
from pathlib import Path

NOT_LEVELS = {"entry", "mapmenu", "mapcredits", "empty"}
_LEVEL = re.compile(r"^Log: Level is Level (\w+)\.MyLevel")
_GOAL = re.compile(r"^ScriptLog: Goal number (\d+) validated")
_KILLED = re.compile(r"^ScriptLog: Killed \w+\.(\w+?)\d* \w+\.(\w+?)\d*\s*$")
_TRAVEL = re.compile(r"^ScriptLog: ProcessServerTravel: (\w+)")
_CLOCK = re.compile(r"^Log: (\d+(?:\.\d+)?)ms ")
_OPEN = "Log: Log file open, "

# Parsing is incremental: the log grows by a few lines a second, so only new text is read.
_cache: dict[str, tuple[int, bytes, dict, dict]] = {}


def _fresh() -> tuple[dict, dict]:
    return {"session": None, "map": None, "deaths": 0, "kills": 0, "credits": 0}, {"start": None, "clock": None, "left": None}


def parse(text: str, out: dict | None = None, st: dict | None = None) -> tuple[dict, dict]:
    """Fold log lines into the fields (`out`) and the parser's own state (`st`)."""
    if out is None or st is None:
        out, st = _fresh()
    for line in text.splitlines():
        if line.startswith(_OPEN):
            out, st = _fresh()
            out["session"] = line[len(_OPEN):].strip()
            continue
        m = _CLOCK.match(line)
        if m:
            st["clock"] = float(m.group(1))
            if st["left"] and st["start"] is not None:        # first clock after finishing a map
                out[f"secs:{st['left']}"] = round((st["clock"] - st["start"]) / 1000, 1)
                st["left"] = None
            continue
        m = _LEVEL.match(line)
        if m:
            name = m.group(1).lower()
            out["map"] = name
            st["start"] = st["clock"]
            if name not in NOT_LEVELS:
                out[f"kills:{name}"] = 0
            if name == "mapcredits":
                out["credits"] = 1
            continue
        cur = out["map"]
        if cur is None or cur in NOT_LEVELS:
            continue
        m = _GOAL.match(line)
        if m:
            out[f"goal:{cur}:{m.group(1)}"] = 1
            continue
        m = _KILLED.match(line)
        if m:
            killer, victim = m.groups()
            if victim == "XIIIPlayerController":
                out["deaths"] += 1
            elif killer == "XIIIPlayerController":
                out["kills"] += 1
                out[f"kills:{cur}"] = out.get(f"kills:{cur}", 0) + 1
            continue
        m = _TRAVEL.match(line)
        if m and m.group(1).lower() != cur:
            out[f"done:{cur}"] = 1
            st["left"] = cur
    return out, st


def flat(path: str | Path) -> dict:
    """The fields for a log file, reading only what was added since the last call. A line still
    being written (no newline yet) waits for the next call; a log that started over is read anew."""
    key = str(path)
    data = Path(path).read_bytes()
    end = data.rfind(b"\n") + 1
    head = data[:64]
    cached = _cache.get(key)
    if cached and cached[1] == head and cached[0] <= end:
        out, st = parse(data[cached[0]:end].decode("latin-1"), dict(cached[2]), dict(cached[3]))
    else:
        out, st = parse(data[:end].decode("latin-1"))
    _cache[key] = (end, head, out, st)
    return dict(out)
