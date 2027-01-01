# SPDX-License-Identifier: GPL-3.0-or-later
"""Live Ren'Py reading: the game's own Python variables, straight from the running game's memory.

Ren'Py games (6.x and 7.x) run on CPython 2.7. Everything a game knows lives in two places:

- the store, Ren'Py's namespace for game variables (`store` in sys.modules): what the script is doing
  right now (points in a minigame, the current chapter...);
- `persistent`, the object Ren'Py writes to the persistent file: what the player has done across
  playthroughs (endings reached, flags) and `_seen_ever`, every label the game has ever run.

This module finds the interpreter from python27's exported `PyInterpreterState_Head` (no addresses
to hunt, so it works for any build of the same Python), walks sys.modules -> store, and reads plain
values: ints, bools, floats, strings, lists, dicts and object attributes. It never writes and never
runs code in the game.

CPython 2.7 object layouts (P = pointer size, L = C long: 4 on Windows, P elsewhere):
  PyObject       refcnt @0, type @P
  PyTypeObject   tp_name @3P, tp_dictoffset @36P
  int / bool     ob_ival (long) @2P          float  ob_fval (double) @2P
  str            ob_size @2P, ob_shash (long) @3P, ob_sval @3P+L+4
  unicode        length @2P, str (Py_UNICODE*) @3P
  list           ob_size @2P, ob_item @3P    tuple  ob_size @2P, items inline @3P
  dict           ma_used @3P, ma_mask @4P, ma_table @5P; entries (hash, key, value) of 3P each
  module         md_dict @2P                 old-style instance  in_dict @3P
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from prism.core import memreader

PYTHON_MODULES = ("python27.dll", "libpython2.7.so.1.0", "libpython2.7.so", "libpython2.7.dylib")


class NotRenpy(Exception):
    pass


# --------------------------------------------------------------------------
# Finding the interpreter

def _pe_exports(proc, base: int) -> dict[str, int]:
    """Exported symbol name -> address, from a loaded DLL's export table in memory."""
    rd = proc.read
    e_lfanew = struct.unpack("<I", rd(base + 0x3C, 4))[0]
    magic = struct.unpack("<H", rd(base + e_lfanew + 24, 2))[0]
    dd = base + e_lfanew + 24 + (96 if magic == 0x10B else 112)      # data directories
    exp_rva, exp_size = struct.unpack("<II", rd(dd, 8))
    if not exp_rva:
        return {}
    exp = rd(base + exp_rva, 40)
    n_funcs, n_names, funcs, names, ords = struct.unpack("<IIIII", exp[20:40])
    name_rvas = struct.unpack(f"<{n_names}I", rd(base + names, 4 * n_names))
    ordinals = struct.unpack(f"<{n_names}H", rd(base + ords, 2 * n_names))
    func_rvas = struct.unpack(f"<{n_funcs}I", rd(base + funcs, 4 * n_funcs))
    out = {}
    for rva, o in zip(name_rvas, ordinals):
        raw = rd(base + rva, 64)
        out[raw.split(b"\0")[0].decode("ascii", "replace")] = base + func_rvas[o]
    return out


def _elf_symbols(path: str, wanted: set[str]) -> dict[str, int]:
    """Symbol name -> value (relative to the load address) from a shared library on disk."""
    data = Path(path).read_bytes()
    if data[:4] != b"\x7fELF":
        return {}
    is64 = data[4] == 2
    if is64:
        shoff, = struct.unpack_from("<Q", data, 0x28)
        shentsize, shnum = struct.unpack_from("<HH", data, 0x3A)
    else:
        shoff, = struct.unpack_from("<I", data, 0x20)
        shentsize, shnum = struct.unpack_from("<HH", data, 0x2E)
    sections = []
    for i in range(shnum):
        off = shoff + i * shentsize
        if is64:
            _n, typ, _f, _a, offset, size, link, _i, _al, entsize = struct.unpack_from("<IIQQQQIIQQ", data, off)
        else:
            _n, typ, _f, _a, offset, size, link, _i, _al, entsize = struct.unpack_from("<IIIIIIIIII", data, off)
        sections.append((typ, offset, size, link, entsize))
    out = {}
    for typ, offset, size, link, entsize in sections:
        if typ not in (2, 11) or not entsize:          # SYMTAB, DYNSYM
            continue
        stroff = sections[link][1]
        for j in range(size // entsize):
            e = offset + j * entsize
            if is64:
                name_off, _info, _other, _shndx, value, _sz = struct.unpack_from("<IBBHQQ", data, e)
            else:
                name_off, value, _sz, _info, _other, _shndx = struct.unpack_from("<IIIBBH", data, e)
            end = data.index(b"\0", stroff + name_off)
            name = data[stroff + name_off:end].decode("ascii", "replace")
            if name in wanted and value:
                out.setdefault(name, value)
    return out


def _decode_head(proc, func: int, p: int) -> int | None:
    """The address of `interp_head`, from the machine code of PyInterpreterState_Head():
    Windows 32-bit:  mov eax,[abs32]; ret
    Linux i686 PIC:  call thunk(ecx=next); add ecx,imm32; ...; mov eax,[ecx+disp32]; ret
    x86-64:          mov rax,[rip+disp32]; ret"""
    code = proc.read(func, 48)
    if code[0] == 0xA1 and p == 4:
        return struct.unpack_from("<I", code, 1)[0]
    if code[0] == 0x48 and code[1] == 0x8B and code[2] == 0x05:
        return func + 7 + struct.unpack_from("<i", code, 3)[0]
    if code[0] == 0xE8:
        ecx = func + 5
        i = code.find(b"\x81\xc1")
        j = code.find(b"\x8b\x81")
        if i > 0 and j > i:
            ecx += struct.unpack_from("<i", code, i + 2)[0]
            return (ecx + struct.unpack_from("<i", code, j + 2)[0]) & 0xFFFFFFFF
    return None


def _python_hash(s: bytes, long_bits: int, prefix: int = 0, suffix: int = 0) -> int:
    """Python 2's str hash (the value a dict stores next to each str key)."""
    if not s:
        return 0
    mask = (1 << long_bits) - 1
    x = (prefix ^ (s[0] << 7)) & mask
    for c in s:
        x = ((1000003 * x) & mask) ^ c
    x ^= len(s)
    x ^= suffix
    x &= mask
    if x >= 1 << (long_bits - 1):
        x -= 1 << long_bits
    return -2 if x == -1 else x


# --------------------------------------------------------------------------
# Reading objects

class Python27:
    """Reads Python 2.7 objects out of another process."""

    def __init__(self, proc):
        self.proc = proc
        self.p = P = proc.pointer_size
        self.module = None
        for name, base, _size in proc.modules():
            if name.lower() in PYTHON_MODULES or name.lower().startswith("libpython2.7"):
                self.module = (name, base)
                break
        if not self.module:
            raise NotRenpy("no Python 2.7 in this process")
        # A Windows build (python27.dll, also under Proton/Wine) has 4-byte C longs; Linux and macOS
        # builds have pointer-sized ones.
        self.windows = self.module[0].lower().endswith(".dll")
        self.L = 4 if self.windows else P
        self._ucs = None
        self.ptr_fmt = "<I" if P == 4 else "<Q"
        self.ssize_fmt = "<i" if P == 4 else "<q"
        self.long_fmt = "<i" if self.L == 4 else "<q"
        self.sval = 3 * P + self.L + 4
        self._types: dict[int, str] = {}
        self._slots: dict[tuple[int, bytes], int] = {}
        self.hash_secret = (0, 0)
        self.interp = None
        self._head = None
        self._tstate = None
        self._find_interpreter()

    # -- setup
    def _find_interpreter(self):
        name, base = self.module
        if name.lower().endswith(".dll"):
            ex = _pe_exports(self.proc, base)
            head_fn = ex.get("PyInterpreterState_Head")
            tstate = ex.get("_PyThreadState_Current")
            secret = ex.get("_Py_HashSecret")
        else:
            path = self.proc.module_path(name)
            syms = _elf_symbols(path, {"PyInterpreterState_Head", "interp_head", "_PyThreadState_Current",
                                       "_Py_HashSecret"}) if path else {}
            head_fn = base + syms["PyInterpreterState_Head"] if "PyInterpreterState_Head" in syms else None
            self._head = base + syms["interp_head"] if "interp_head" in syms else None
            tstate = base + syms["_PyThreadState_Current"] if "_PyThreadState_Current" in syms else None
            secret = base + syms["_Py_HashSecret"] if "_Py_HashSecret" in syms else None
        if head_fn and not self._head:
            self._head = _decode_head(self.proc, head_fn, self.p)
        self._tstate = tstate
        if secret:
            try:
                fmt = self.long_fmt[1]
                self.hash_secret = struct.unpack("<" + fmt * 2, self.proc.read(secret, 2 * self.L))
            except OSError:
                pass
        if not self._head and not self._tstate:
            raise NotRenpy("couldn't find the Python interpreter")

    def interpreter(self) -> int | None:
        if self.interp:
            return self.interp
        if self._head:
            self.interp = self.ptr(self._head) or None
        if not self.interp and self._tstate:             # only set while a thread holds the GIL
            ts = self.ptr(self._tstate)
            if ts:
                self.interp = self.ptr(ts + self.p) or None
        return self.interp

    # -- raw
    def ptr(self, addr: int) -> int:
        return struct.unpack(self.ptr_fmt, self.proc.read(addr, self.p))[0]

    def ssize(self, addr: int) -> int:
        return struct.unpack(self.ssize_fmt, self.proc.read(addr, self.p))[0]

    def type_name(self, obj: int) -> str:
        t = self.ptr(obj + self.p)
        if t not in self._types:
            raw = self.proc.read(self.ptr(t + 3 * self.p), 64)
            self._types[t] = raw.split(b"\0")[0].decode("ascii", "replace")
        return self._types[t]

    # -- values
    def str_bytes(self, obj: int, limit: int = 4096) -> bytes:
        n = self.ssize(obj + 2 * self.p)
        if n < 0 or n > limit:
            raise ValueError("string too long")
        return self.proc.read(obj + self.sval, n) if n else b""

    def unicode(self, obj: int, limit: int = 4096) -> str:
        n = self.ssize(obj + 2 * self.p)
        if n < 0 or n > limit:
            raise ValueError("string too long")
        buf = self.ptr(obj + 3 * self.p)
        if self._ucs is None:                      # Py_UNICODE: 2 bytes (UCS-2 builds) or 4 (UCS-4)
            sysd = self.module_dict("sys")
            mu = self.dict_get(sysd, "maxunicode") if sysd else None
            self._ucs = 2 if (mu and self.value(mu) == 0xFFFF) or (not mu and self.windows) else 4
        width = self._ucs
        raw = self.proc.read(buf, n * width) if n else b""
        return raw.decode("utf-16-le" if width == 2 else "utf-32-le", "replace")

    def value(self, obj: int, depth: int = 2):
        """A Python value for simple objects; containers to `depth` levels; None for anything else."""
        if not obj:
            return None
        t = self.type_name(obj)
        if t == "NoneType":
            return None
        if t == "bool":
            return bool(struct.unpack(self.long_fmt, self.proc.read(obj + 2 * self.p, self.L))[0])
        if t == "int":
            return struct.unpack(self.long_fmt, self.proc.read(obj + 2 * self.p, self.L))[0]
        if t == "float":
            return struct.unpack("<d", self.proc.read(obj + 2 * self.p, 8))[0]
        if t == "str":
            return self.str_bytes(obj).decode("utf-8", "replace")
        if t == "unicode":
            return self.unicode(obj)
        if depth <= 0:
            return None
        if t in ("list", "RevertableList") or self._is_list(obj):
            return [self.value(x, depth - 1) for x in self.list_items(obj)]
        if t == "tuple":
            return tuple(self.value(x, depth - 1) for x in self.tuple_items(obj))
        return None

    def _is_list(self, obj: int) -> bool:
        return False

    def list_items(self, obj: int, limit: int = 4096) -> list[int]:
        n = self.ssize(obj + 2 * self.p)
        if n < 0 or n > limit:
            return []
        items = self.ptr(obj + 3 * self.p)
        if not n:
            return []
        return list(struct.unpack("<" + self.ptr_fmt[1] * n, self.proc.read(items, n * self.p)))

    def tuple_items(self, obj: int, limit: int = 256) -> list[int]:
        n = self.ssize(obj + 2 * self.p)
        if n < 0 or n > limit:
            return []
        return list(struct.unpack("<" + self.ptr_fmt[1] * n, self.proc.read(obj + 3 * self.p, n * self.p))) if n else []

    # -- dicts
    def _key_is(self, key_obj: int, key: bytes) -> bool:
        """Ren'Py keys are str or unicode (labels in _seen_ever are unicode); Python 2 gives an ASCII
        str and the same unicode string the same hash, so one probe finds either."""
        try:
            t = self.type_name(key_obj)
            if t == "str":
                return self.str_bytes(key_obj, 1024) == key
            if t == "unicode":
                return self.unicode(key_obj, 1024).encode("utf-8") == key
        except (OSError, ValueError, UnicodeError):
            pass
        return False

    def dict_get(self, d: int, key: str) -> int | None:
        """The value object stored under a str key, or None. Uses the same probing as CPython (so a
        lookup costs a few reads even in a dict of thousands), checking each candidate's key."""
        k = key.encode("utf-8")
        P = self.p
        mask = self.ssize(d + 4 * P)
        table = self.ptr(d + 5 * P)
        esz = 3 * P
        cached = self._slots.get((d, k))
        if cached is not None and cached <= mask:
            e = table + cached * esz
            kp, vp = struct.unpack("<" + self.ptr_fmt[1] * 2, self.proc.read(e + P, 2 * P))
            if kp and self._key_is(kp, k):
                return vp or None
        h = _python_hash(k, 8 * self.L, *self.hash_secret)
        umask = (1 << (8 * P)) - 1
        perturb = h & umask
        i = h & mask
        for _ in range(64):
            e = table + (i & mask) * esz
            eh, kp, vp = struct.unpack("<" + self.ssize_fmt[1] + self.ptr_fmt[1] * 2, self.proc.read(e, esz))
            if not kp:
                return None
            if eh == h and self._key_is(kp, k):
                self._slots[(d, k)] = i & mask
                return vp or None
            i = ((i << 2) + i + perturb + 1) & umask
            perturb >>= 5
        return None

    def dict_items(self, d: int, limit: int = 65536):
        """(key, value object) for every str key; for small dicts and checks."""
        P = self.p
        mask = self.ssize(d + 4 * P)
        if mask < 0 or mask + 1 > limit:
            return
        table = self.proc.read(self.ptr(d + 5 * P), (mask + 1) * 3 * P)
        fmt = "<" + self.ssize_fmt[1] + self.ptr_fmt[1] * 2
        for j in range(mask + 1):
            _h, kp, vp = struct.unpack_from(fmt, table, j * 3 * P)
            if kp and vp:
                try:
                    t = self.type_name(kp)
                    if t == "str":
                        yield self.str_bytes(kp, 1024).decode("utf-8", "replace"), vp
                    elif t == "unicode":
                        yield self.unicode(kp, 1024), vp
                except (OSError, ValueError):
                    continue

    def dict_len(self, d: int) -> int:
        return self.ssize(d + 3 * self.p)

    # -- objects
    def instance_dict(self, obj: int) -> int | None:
        if self.type_name(obj) == "instance":                 # old-style class
            return self.ptr(obj + 3 * self.p) or None
        t = self.ptr(obj + self.p)
        off = self.ssize(t + 36 * self.p)
        if off <= 0:
            return None
        return self.ptr(obj + off) or None

    def attr(self, obj: int, name: str) -> int | None:
        d = self.instance_dict(obj)
        return self.dict_get(d, name) if d else None

    def modules(self) -> int | None:
        interp = self.interpreter()
        return self.ptr(interp + 2 * self.p) if interp else None

    def module_dict(self, name: str) -> int | None:
        mods = self.modules()
        if not mods:
            return None
        m = self.dict_get(mods, name)
        return self.ptr(m + 2 * self.p) if m else None


# --------------------------------------------------------------------------
# A Ren'Py game

class Renpy:
    """The store and persistent of a running Ren'Py game."""

    def __init__(self, proc):
        self.py = Python27(proc)
        self._store = None

    def store(self) -> int | None:
        """Looked up each time (one dict probe): a full restart of the game can rebuild the store."""
        return self.py.module_dict("store")

    def config(self, name: str):
        """One of the game's own settings (renpy.config)."""
        c = self.py.module_dict("renpy.config")
        v = self.py.dict_get(c, name) if c else None
        return self.py.value(v) if v else None

    def var(self, name: str, depth: int = 2):
        """A store variable's value (None if unset or not a plain value)."""
        s = self.store()
        if not s:
            return None
        obj = self.py.dict_get(s, name)
        return self.py.value(obj, depth) if obj else None

    def persistent(self) -> int | None:
        s = self.store()
        return self.py.dict_get(s, "persistent") if s else None

    def pvar(self, name: str, depth: int = 2):
        p = self.persistent()
        if not p:
            return None
        obj = self.py.attr(p, name)
        return self.py.value(obj, depth) if obj else None

    def pdict_get(self, name: str, key: str):
        """persistent.<name>[key], for a dict field (e.g. _changed: when each field last changed)."""
        p = self.persistent()
        d = self.py.attr(p, name) if p else None
        obj = self.py.dict_get(d, key) if d else None
        return self.py.value(obj) if obj else None

    def seen_labels(self, names: list[str]) -> set[str]:
        """Which of these labels the game has ever run (persistent._seen_ever)."""
        p = self.persistent()
        seen = self.py.attr(p, "_seen_ever") if p else None
        if not seen:
            return set()
        return {n for n in names if self.py.dict_get(seen, n)}


def find_renpy_process(proc, pointer_size: int):
    """The process to read: `proc` itself if Python lives in it, else the child that runs the game
    (Ren'Py's top-level .exe can start the real one from lib/)."""
    try:
        return Renpy(proc), proc
    except NotRenpy:
        pass
    for pid in memreader.descendants(proc.pid):
        try:
            child = memreader.open_process(pid, pointer_size)
        except (OSError, PermissionError):
            continue
        try:
            return Renpy(child), child
        except (NotRenpy, OSError):
            child.close()
    raise NotRenpy("no Ren'Py game in this process or its children")
