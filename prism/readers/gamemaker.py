# SPDX-License-Identifier: GPL-3.0-or-later
"""GameMaker support: what a GameMaker game's data.win and running process can tell us.

- data.win is the game's data file, next to the .exe. Its ROOM chunk names every room, so a
  room number read from memory becomes a readable name ("room_ruins1"). Its MD5 identifies the
  exact game version, so the right memory routes are used.
- The current room number lives in the runner (the .exe). Its address is found by a signature
  scan: a byte pattern from the runner's code that loads it, which keeps working even when
  the .exe loads at a different address.

Everything here is read-only.
"""
from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path


# --------------------------------------------------------------------------
# data.win

def chunks(path: Path) -> dict[str, tuple[int, int]]:
    """{chunk name: (offset of its content, size)} for a data.win (an IFF 'FORM' file)."""
    out = {}
    with open(path, "rb") as f:
        head = f.read(8)
        if head[:4] != b"FORM":
            raise ValueError(f"{path} is not a GameMaker data file")
        end = 8 + struct.unpack("<I", head[4:])[0]
        pos = 8
        while pos + 8 <= end:
            f.seek(pos)
            name, size = struct.unpack("<4sI", f.read(8))
            out[name.decode("ascii", "replace")] = (pos + 8, size)
            pos += 8 + size
    return out


def _string_at(f, ptr: int) -> str:
    """GameMaker string references point at the text; its length sits in the 4 bytes before."""
    f.seek(ptr - 4)
    n = struct.unpack("<I", f.read(4))[0]
    return f.read(n).decode("utf-8", "replace")


def room_names(path: Path) -> list[str]:
    """Room names in room-number order, from the ROOM chunk."""
    where = chunks(path).get("ROOM")
    if not where:
        return []
    start, _size = where
    with open(path, "rb") as f:
        f.seek(start)
        count = struct.unpack("<I", f.read(4))[0]
        ptrs = struct.unpack(f"<{count}I", f.read(4 * count))
        names = []
        for p in ptrs:
            f.seek(p)
            names.append(_string_at(f, struct.unpack("<I", f.read(4))[0]))
    return names


def file_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest().upper()


# --------------------------------------------------------------------------
# Signature scan

def pattern_regex(pattern: str) -> re.Pattern:
    """'E8 ?? ?? 8B 0D' -> a bytes regex where ?? matches any byte."""
    parts = [b"." if tok == "??" else re.escape(bytes([int(tok, 16)])) for tok in pattern.split()]
    return re.compile(b"".join(parts), re.DOTALL)


def scan_module(proc, module: str, pattern: str) -> int | None:
    """Address of the first match of `pattern` inside a loaded module, or None."""
    from prism.authoring import hunter
    span = next(((b, s) for n, b, s in proc.modules() if n.lower() == module.lower()), None)
    if not span:
        return None
    base, size = span
    rx = pattern_regex(pattern)
    for addr, data in hunter._read_robust(proc, base, size):
        m = rx.search(data)
        if m:
            return addr + m.start()
    return None


def sigscan_address(proc, module: str, pattern: str, offset: int) -> int | None:
    """Like LiveSplit's SigScanTarget(offset, pattern) with ReadPointer: the address that the
    instruction at match+offset refers to."""
    hit = scan_module(proc, module, pattern)
    if hit is None:
        return None
    return proc.read_pointer(hit + offset)
