# SPDX-License-Identifier: GPL-3.0-or-later
"""Read files out of Fallout 1's MASTER.DAT / CRITTER.DAT (format from Fallout 1 Community Edition,
plib/db/db.cc and plib/assoc/assoc.cc).

Layout (all integers big-endian):
  an "assoc array" of directory names, then one assoc array of files per directory.
  assoc array: size, max, datasize, ptr (4 longs), then `size` entries of
  (1-byte length + name) followed by `datasize` bytes of data (a file entry: flags, offset,
  length, packed length).
File flags: 16 = LZSS, 32 = stored, 64 = chunked (16-bit chunk headers; bit 0x8000 = stored).

    python -m prism.readers.fallout_dat MASTER.DAT list [prefix]
    python -m prism.readers.fallout_dat MASTER.DAT get DATA\\VAULT13.GAM out.txt
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path


def _long(f) -> int:
    return struct.unpack(">i", f.read(4))[0]


def _assoc(f, with_data: bool):
    size, _max, datasize, _ptr = (_long(f) for _ in range(4))
    out = []
    for _ in range(size):
        n = f.read(1)[0]
        name = f.read(n).decode("latin-1")
        data = None
        if with_data and datasize:
            data = struct.unpack(">4i", f.read(16))
        out.append((name, data))
    return out


def lzss(data: bytes, out_len: int | None = None) -> bytes:
    ring = bytearray(b" " * 4096)
    ri = 4078
    out = bytearray()
    i, n = 0, len(data)
    while i < n:
        flags = data[i]; i += 1
        for bit in range(8):
            if i >= n or (out_len is not None and len(out) >= out_len):
                break
            if flags & (1 << bit):
                b = data[i]; i += 1
                out.append(b); ring[ri] = b; ri = (ri + 1) & 0xFFF
            else:
                if i + 1 >= n:
                    i = n
                    break
                lo, hi = data[i], data[i + 1]; i += 2
                off = lo | ((hi & 0xF0) << 4)
                for k in range((hi & 0x0F) + 3):
                    b = ring[(off + k) & 0xFFF]
                    out.append(b); ring[ri] = b; ri = (ri + 1) & 0xFFF
    return bytes(out)


class Dat:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.files: dict[str, tuple[int, int, int, int]] = {}
        with self.path.open("rb") as f:
            dirs = [d for d, _ in _assoc(f, False)]
            for d in dirs:
                for name, de in _assoc(f, True):
                    key = (name if d == "." else d + "\\" + name).upper()
                    self.files[key] = de

    def read(self, name: str) -> bytes:
        flags, offset, length, packed = self.files[name.upper().replace("/", "\\")]
        with self.path.open("rb") as f:
            f.seek(offset)
            kind = (flags or 16) & 0xF0
            if kind == 32:
                return f.read(length)
            if kind == 16:
                return lzss(f.read(packed), length)
            out = bytearray()
            while len(out) < length:
                (v,) = struct.unpack(">H", f.read(2))
                if v & 0x8000:
                    out += f.read(v & 0x7FFF)
                else:
                    out += lzss(f.read(v))
            return bytes(out[:length])


if __name__ == "__main__":
    dat = Dat(sys.argv[1])
    if sys.argv[2] == "list":
        prefix = (sys.argv[3] if len(sys.argv) > 3 else "").upper()
        for k in sorted(dat.files):
            if k.startswith(prefix):
                print(k, dat.files[k][2])
    else:
        data = dat.read(sys.argv[3])
        (Path(sys.argv[4]).write_bytes(data) if len(sys.argv) > 4 else sys.stdout.buffer.write(data))
