# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads what Oblivion achievements need from a save file (.ess): quest stages done and faction ranks.

Read-only, nothing to install. Layout from UESP's "Oblivion Mod:Save File Format" (version 125 saves):
file header, save header with screenshot, plugin list, global data, change records, then the FormIDs
table that change records' irefs point into.

    save = read("autosave.ess")
    save.stage_done("MQ01", 100)       # by quest FormID once names are resolved (see esm.py)
    save.faction_rank(0x0001D5E7)       # the player's rank, or None
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

QUST, NPC_ = 59, 35
PLAYER_BASE = 0x00000007


class SaveError(ValueError):
    pass


@dataclass
class Save:
    player: str = ""
    level: int = 0
    location: str = ""
    game_days: float = 0.0
    play_ms: int = 0
    plugins: list[str] = field(default_factory=list)
    # quest FormID -> {stage index: done?}
    quests: dict[int, dict[int, bool]] = field(default_factory=dict)
    # faction FormID -> rank (-1: expelled/suspended)
    factions: dict[int, int] = field(default_factory=dict)
    # global variable FormID -> value
    globals: dict[int, float] = field(default_factory=dict)

    def stage_done(self, quest: int, stage: int) -> bool:
        return bool(self.quests.get(quest, {}).get(stage))

    def faction_rank(self, faction: int) -> int | None:
        return self.factions.get(faction)


class _R:
    def __init__(self, b: bytes, pos: int = 0):
        self.b, self.p = b, pos

    def take(self, n: int) -> bytes:
        if self.p + n > len(self.b):
            raise SaveError("save file ends early")
        out = self.b[self.p:self.p + n]
        self.p += n
        return out

    def u8(self): return self.take(1)[0]
    def i8(self): return struct.unpack("<b", self.take(1))[0]
    def u16(self): return struct.unpack("<H", self.take(2))[0]
    def u32(self): return struct.unpack("<I", self.take(4))[0]
    def f32(self): return struct.unpack("<f", self.take(4))[0]
    def bstr(self): return self.take(self.u8()).decode("cp1252", "replace")
    def bzstr(self): return self.take(self.u8()).rstrip(b"\0").decode("cp1252", "replace")


def read(path: str | Path) -> Save:
    return parse(Path(path).read_bytes())


def parse(b: bytes) -> Save:
    r = _R(b)
    if r.take(12) != b"TES4SAVEGAME":
        raise SaveError("not an Oblivion save")
    r.take(2)                               # major, minor version
    r.take(16)                              # exeTime (SYSTEMTIME)
    if r.u32() != 125:                      # header version
        raise SaveError("unknown save version")
    header_size = r.u32()
    start = r.p
    s = Save()
    r.u32()                                 # save number
    s.player = r.bzstr()
    s.level = r.u16()
    s.location = r.bzstr()
    s.game_days = r.f32()
    s.play_ms = r.u32()
    r.p = start + header_size               # skip the save time and the screenshot
    s.plugins = [r.bstr() for _ in range(r.u8())]

    form_ids_offset = r.u32()
    records = r.u32()
    r.u32(); r.u32(); r.u32(); r.u32()      # nextObjectid, worldId, worldX, worldY
    r.take(16)                              # pcLocation: cell, x, y, z
    globals_raw = [(r.u32(), r.f32()) for _ in range(r.u16())]
    r.take(r.u16())                         # tes class data (death counts...)
    r.take(r.u16())                         # processes
    r.take(r.u16())                         # special events
    r.take(r.u16())                         # weather
    r.u32()                                 # actors in combat with the player
    for _ in range(r.u32()):                # created records (potions, spells...): mod-file records
        r.take(4)
        size = r.u32()
        r.take(12 + size)
    r.take(r.u16())                         # quick keys
    r.take(r.u16())                         # reticule
    r.take(r.u16())                         # interface
    r.take(r.u16())                         # regions

    # The FormIDs table, for irefs (iref n -> entry n; 0xFF...... are already FormIDs).
    t = _R(b, form_ids_offset)
    table = [t.u32() for _ in range(t.u32())]

    def form(iref: int) -> int:
        if iref >= 0xFF000000:
            return iref
        return table[iref] if iref < len(table) else iref

    s.globals = {form(i): v for i, v in globals_raw}
    for _ in range(records):
        fid = r.u32()
        kind = r.u8()
        flags = r.u32()
        r.u8()                              # version
        data = r.take(r.u16())
        if kind == QUST:
            s.quests[fid] = _quest_stages(data, flags)
        elif kind == NPC_ and fid == PLAYER_BASE:
            s.factions = {form(i): rank for i, rank in _factions(data, flags)}
    return s


def _quest_stages(data: bytes, flags: int) -> dict[int, bool]:
    r = _R(data)
    if flags & 0x00000004:                  # quest flags
        r.u8()
    out: dict[int, bool] = {}
    if flags & 0x10000000:                  # stages
        for _ in range(r.u8()):
            index, done, entries = r.u8(), r.u8(), r.u8()
            r.take(5 * entries)             # per log entry: number, day of year, year
            out[index] = bool(done & 1)
    return out


def _factions(data: bytes, flags: int) -> list[tuple[int, int]]:
    r = _R(data)
    if flags & 0x00000001:                  # form flags
        r.take(4)
    if flags & 0x00000008:                  # base attributes
        r.take(8)
    if flags & 0x00000010:                  # base data
        r.take(16)
    if not flags & 0x00000040:
        return []
    return [(r.u32(), r.i8()) for _ in range(r.u16())]


def _key(fid: int, plugins: list[str]) -> str:
    """A FormID as "<plugin>:<id within it>", so sets don't depend on the player's load order."""
    top = fid >> 24
    plugin = plugins[top] if top < len(plugins) else "save"
    return f"{plugin}:{fid & 0xFFFFFF:06X}"


def flat(path: str | Path) -> dict:
    """The save as the tracker's fields read it:
        "stage:Oblivion.esm:01E723:88"  1 when that quest stage is done
        "rank:Oblivion.esm:02228F"      the player's rank in that faction (-1: expelled)
        "level", "player", "location", "days" (in-game days passed), "hours" (time played)
    Only done stages are listed, so a missing stage reads as "not done"."""
    s = read(path)
    out: dict = {"level": s.level, "player": s.player, "location": s.location,
                 "days": round(s.game_days, 2), "hours": round(s.play_ms / 3_600_000, 2)}
    for fid, stages in s.quests.items():
        k = _key(fid, s.plugins)
        for idx, done in stages.items():
            if done:
                out[f"stage:{k}:{idx}"] = 1
    for fid, rank in s.factions.items():
        out[f"rank:{_key(fid, s.plugins)}"] = rank
    return out
