# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads quest and faction names from Oblivion's data files (Oblivion.esm, Knights.esp, ...).

Only used when making a set (to turn "MQ01 stage 100" into FormIDs and check stages exist); the app
itself only needs the FormIDs written into the set. TES4 mod file layout from UESP: records (type,
size, flags, FormID, version) inside GRUP groups; compressed records (flag 0x00040000) are zlib.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

WANT = {b"QUST", b"FACT"}


@dataclass
class Quest:
    form_id: int
    editor_id: str
    name: str = ""
    stages: list[int] = field(default_factory=list)
    # stage -> journal texts written at that stage, and the stages that complete the quest
    log: dict[int, list[str]] = field(default_factory=dict)
    completes: list[int] = field(default_factory=list)


@dataclass
class Faction:
    form_id: int
    editor_id: str
    name: str = ""
    ranks: dict[int, str] = field(default_factory=dict)


def _subrecords(data: bytes):
    p, big = 0, None
    while p + 6 <= len(data):
        t = data[p:p + 4]
        size = struct.unpack_from("<H", data, p + 4)[0]
        p += 6
        if t == b"XXXX":
            big = struct.unpack_from("<I", data, p)[0]
            p += size
            continue
        if big is not None:
            size, big = big, None
        yield t, data[p:p + size]
        p += size


def _z(b: bytes) -> str:
    return b.split(b"\0")[0].decode("cp1252", "replace")


def read(path: str | Path, mod_index: int = 0) -> tuple[dict[str, Quest], dict[str, Faction]]:
    """Quests and factions by editor ID. `mod_index` is the plugin's place in the load order (the
    top byte of its own FormIDs: Oblivion.esm 0, the next plugin 1, ...)."""
    b = Path(path).read_bytes()
    quests: dict[str, Quest] = {}
    factions: dict[str, Faction] = {}
    p = 0
    # The file header record (TES4) lists the plugin's masters: FormIDs whose top byte is below their
    # count point into those masters; the rest are the plugin's own.
    masters = 0
    end = len(b)
    while p + 20 <= end:
        t = b[p:p + 4]
        size = struct.unpack_from("<I", b, p + 4)[0]
        if t == b"GRUP":
            label = b[p + 8:p + 12]
            if label in WANT or struct.unpack_from("<I", b, p + 12)[0] != 0:
                p += 20                     # step inside groups we want (and their sub-groups)
            else:
                p += size                   # skip whole top groups we don't need
            continue
        flags, fid = struct.unpack_from("<II", b, p + 8)
        data = b[p + 20:p + 20 + size]
        p += 20 + size
        if t == b"TES4":
            masters = sum(1 for st, _ in _subrecords(data) if st == b"MAST")
            continue
        if t not in WANT:
            continue
        if flags & 0x00040000:
            data = zlib.decompress(data[4:])
        top = fid >> 24
        fid = (fid & 0xFFFFFF) | ((mod_index if top >= masters else top) << 24)
        subs = list(_subrecords(data))
        edid = next((_z(v) for st, v in subs if st == b"EDID"), "")
        name = next((_z(v) for st, v in subs if st == b"FULL"), "")
        if t == b"QUST":
            q = Quest(fid, edid, name)
            cur = None
            for st, v in subs:
                if st == b"INDX":
                    cur = struct.unpack("<H", v[:2])[0] if len(v) >= 2 else v[0]
                    q.stages.append(cur)
                elif st == b"QSDT" and cur is not None and v and v[0] & 0x01 and cur not in q.completes:
                    q.completes.append(cur)        # this log entry finishes the quest
                elif st == b"CNAM" and cur is not None:
                    q.log.setdefault(cur, []).append(_z(v))
            quests[edid] = q
        else:
            ranks, cur = {}, None
            for st, v in subs:
                if st == b"RNAM":
                    cur = struct.unpack("<i", v[:4])[0]
                elif st == b"MNAM" and cur is not None:
                    ranks[cur] = _z(v)
            factions[edid] = Faction(fid, edid, name, ranks)
    return quests, factions
