# SPDX-License-Identifier: GPL-3.0-or-later
"""Live reader for Fallout 1 (Steam, 1.2 Windows): game variables, time, difficulty, map, PC stats
and kill counts, read straight from the running game. Read-only, no injection, no mods.

Addresses come from Fallout 1 Community Edition (github.com/alexbatalov/fallout1-ce), whose source
names each variable of the original FALLOUTW.EXE with its address, checked against the Steam
executables' code:

  game_get_global_var (0x43C5E8) reads game_global_vars (0x504FC8) and their count (0x504FCC);
  the game's quest list (pipboy.cc) is a table of those variables: 1 = active, 2+ = done.
  fallout_game_time 0x5078C0: tenths of a second since the start (Dec 5 2161, 07:21).
  game_difficulty 0x661F1C, combat_difficulty 0x661F14 (0 easy, 1 normal, 2 hard).
  map_data 0x6302D0 (+4: the map file name, e.g. "TARDIS.MAP").
  curr_pc_stat 0x6651FC: unspent skill points, level, experience, reputation, karma.
  pc_kill_counts 0x56BF24: one count per creature type (man, woman, child, super mutant...).
  map_get_global_var (0x473E18) reads map_global_vars (0x505AEC) and their count (0x505AF4): the current
  map's own variables, SSL's map_var(n). In the HR build the same function is at 0x474258 and reads
  0x505BE0 / 0x505BE8 (found by its code and its error text, "attempt to reference map var").

Steam ships two builds: FALLOUTW.EXE and falloutwHR.exe (the high-resolution patch's copy). The
HR build's code and data sit a little further on; every address below was matched to it by the
surrounding code bytes (tools/fallout1_xfer.py). The build is recognised by its accessor's bytes.
"""
from __future__ import annotations

import struct
import time

# Code of game_get_global_var, minus the two addresses: identifies a build.
_GETVAR = bytes.fromhex("5285c07c")       # push edx; test eax,eax; jl ...; then cmp eax,[count]

BUILDS = {
    "1.2": {"getvar": 0x43C5E8, "gvars": 0x504FC8, "gvar_count": 0x504FCC, "time": 0x5078C0,
            "game_difficulty": 0x661F1C, "combat_difficulty": 0x661F14, "map": 0x6302D0,
            "pc_stat": 0x6651FC, "kills": 0x56BF24, "dude": 0x65F618, "map_vars": 0x505AEC, "map_var_count": 0x505AF4},
    "1.2 hi-res": {"getvar": 0x43C998, "gvars": 0x5050BC, "gvar_count": 0x5050C0, "time": 0x5079B0,
                   "game_difficulty": 0x661F3C, "combat_difficulty": 0x661F34, "map": 0x6302F0,
                   "pc_stat": 0x66521C, "kills": 0x56BF44, "dude": 0x65F638, "map_vars": 0x505BE0,
                   "map_var_count": 0x505BE8},
}

PC_STATS = ("unspent_skill_points", "level", "experience", "reputation", "karma")
KILL_TYPES = ("man", "woman", "child", "super_mutant", "ghoul", "brahmin", "radscorpion", "rat",
              "floater", "centaur", "robot", "dog", "mantis", "deathclaw", "plant")
TICKS_PER_DAY = 10 * 60 * 60 * 24
START_TIME = (7 * 60 * 60 + 21 * 60) * 10      # the game starts at 07:21 on day 1


class Engine:
    """Reads Fallout 1's state from a running FALLOUTW.EXE / falloutwHR.exe."""

    def __init__(self, proc):
        self.proc = proc
        self.build = None
        self.a: dict = {}
        self._loads, self._last = 0, None
        self._settled_from = None             # when the game last came into view (see playing())
        for name, a in BUILDS.items():
            try:
                code = proc.read(a["getvar"], 16)
            except Exception:
                continue
            if code[:4] == _GETVAR and code[5:7] == b"\x3b\x05" and struct.unpack_from("<I", code, 7)[0] == a["gvar_count"]:
                self.build, self.a = name, a
                break

    @property
    def ok(self) -> bool:
        return self.build is not None

    def _i32(self, addr: int) -> int:
        return struct.unpack("<i", self.proc.read(addr, 4))[0]

    def in_game(self) -> bool:
        """A game is being played: a map is open and the clock has moved off the start time.

        At the main menu the variables and the player object already exist, holding a new game's
        defaults, and after "Exit Game" the last map's name even stays set (both seen running the
        game under Wine). Those defaults would show up as a fresh character, before the player's
        save is loaded, so the reset clock (07:21 on day 1, exactly) marks them; a new game's
        clock moves off it as soon as play starts."""
        return bool(self.ok and self._i32(self.a["gvar_count"]) > 0 and self._i32(self.a["dude"])
                    and self.map_name() and self.game_time() > START_TIME)

    SETTLE_SECONDS = 1.0

    def playing(self, now: float | None = None) -> bool:
        """in_game(), and for SETTLE_SECONDS already. Loading a save opens its map before the
        kill counts and stats are read in (SlotMap2Game comes before critter_kill_count_load and
        stat_load), so for a moment a loaded save shows its map with no kills: seen under Wine, a
        read in that moment made a loaded rat kill look like one done live. Walking to another
        map blanks the name for a moment too, which only delays a read by a second."""
        now = time.monotonic() if now is None else now
        if not self.in_game():
            self._settled_from = None
            return False
        if self._settled_from is None:
            self._settled_from = now
        return now - self._settled_from >= self.SETTLE_SECONDS

    def loads_seen(self) -> int:
        """How many saves were loaded since attaching. Game time, experience and kill counts only
        grow in play. Loading a save (in game) and leaving to the main menu both reset them first
        (game_reset), so one going down marks a load; loading from the menu then counts too,
        since the tracker treats the first values after a load as imported. Walking to another
        map empties the map name for a moment (map_save_in_game) but resets nothing, so it isn't
        a load. A later save of the same character, loaded without the reset being seen, can't be
        told from play."""
        try:
            if not self.ok:
                return self._loads
            now = (self.game_time(), self.pc_stats()["experience"], sum(self.kills().values()))
        except Exception:                      # mid-load or the game just closed: next tick
            return self._loads
        if self._last is not None and any(n < o for n, o in zip(now, self._last)):
            self._loads += 1
        self._last = now
        return self._loads

    def gvars(self) -> list[int]:
        n = self._i32(self.a["gvar_count"])
        ptr = struct.unpack("<I", self.proc.read(self.a["gvars"], 4))[0]
        if not ptr or not 0 < n < 4096:
            return []
        return list(struct.unpack(f"<{n}i", self.proc.read(ptr, 4 * n)))

    def gvar(self, i: int) -> int | None:
        v = self.gvars()
        return v[i] if 0 <= i < len(v) else None

    def map_var(self, i: int) -> int | None:
        """The current map's variable i (SSL map_var(i)); None if the map has fewer."""
        n = self._i32(self.a["map_var_count"])
        ptr = struct.unpack("<I", self.proc.read(self.a["map_vars"], 4))[0]
        if not ptr or not 0 <= i < n or n > 4096:
            return None
        return struct.unpack("<i", self.proc.read(ptr + 4 * i, 4))[0]

    def game_time(self) -> int:
        return struct.unpack("<I", self.proc.read(self.a["time"], 4))[0]

    def day(self) -> int:
        """Day of the adventure, 1 on the first day."""
        return 1 + max(0, self.game_time() - START_TIME) // TICKS_PER_DAY

    def difficulty(self) -> dict:
        return {"game": self._i32(self.a["game_difficulty"]), "combat": self._i32(self.a["combat_difficulty"])}

    def map_name(self) -> str:
        raw = self.proc.read(self.a["map"] + 4, 16)
        return raw.split(b"\0", 1)[0].decode("latin-1").upper()

    def pc_stats(self) -> dict:
        vals = struct.unpack("<5i", self.proc.read(self.a["pc_stat"], 20))
        return dict(zip(PC_STATS, vals))

    def kills(self) -> dict:
        vals = struct.unpack(f"<{len(KILL_TYPES)}i", self.proc.read(self.a["kills"], 4 * len(KILL_TYPES)))
        return dict(zip(KILL_TYPES, vals))

    def read(self, spec: dict):
        """A set field: {"gvar": n} | {"count_nonzero": [n, ...]} | {"time": "day"} | {"difficulty": "game"|"combat"} |
        {"map": "TARDIS.MAP"} (1 while on it) | {"pc_stat": "level"} | {"kills": "deathclaw"} |
        {"map_var": ["JUNKENT.MAP", 3]} (that map's variable, only while on it; None elsewhere)."""
        if not self.playing():
            return None
        if "gvar" in spec:
            return self.gvar(spec["gvar"])
        if "count_nonzero" in spec:              # how many of these variables are set (e.g. holodisks read)
            v = self.gvars()
            return sum(1 for i in spec["count_nonzero"] if 0 <= i < len(v) and v[i])
        if "time" in spec:
            return self.day()
        if "difficulty" in spec:
            return self.difficulty()[spec["difficulty"]]
        if "map" in spec:
            # A map loaded from a save is named after its save file (V13ENT.SAV): compare the stem.
            stem = lambda n: n.upper().rsplit(".", 1)[0]
            return 1 if stem(self.map_name()) == stem(spec["map"]) else 0
        if "map_var" in spec:
            m, i = spec["map_var"]
            stem = lambda n: n.upper().rsplit(".", 1)[0]
            return self.map_var(i) if stem(self.map_name()) == stem(m) else None
        if "pc_stat" in spec:
            return self.pc_stats()[spec["pc_stat"]]
        if "kills" in spec:
            return self.kills()[spec["kills"]]
        return None
