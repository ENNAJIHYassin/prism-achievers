# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds an Unreal Engine 1/2 game's objects by name in its running process: no address hunting.

Core.dll exports the engine's two master tables, so their addresses come from the DLL itself:
    ?GObjObjects@UObject@@0V?$TArray@PAVUObject@@@@A   every live UObject (TArray: data, num, max)
    ?Names@FName@@0V?$TArray@PAUFNameEntry@@@@A        every name (FNameEntry: ..., the text)
Where a UObject keeps its name, class and outer, and where an FNameEntry keeps its text, differ a
little between engine builds, so they are worked out from the tables themselves (name 0 is always
"None"; the class of a class is "Class"; packages have no outer) rather than assumed.
"""
from __future__ import annotations

import struct

EXPORT_OBJECTS = "?GObjObjects@UObject@@0V?$TArray@PAVUObject@@@@A"
EXPORT_NAMES = "?Names@FName@@0V?$TArray@PAUFNameEntry@@@@A"
HEADER = 0x40          # bytes of each UObject read to find its name/class/outer


def exports(proc, module: str) -> dict[str, int]:
    """A loaded DLL's exported symbols -> address, read from its PE header in memory."""
    base = proc.module_base(module)
    if not base:
        return {}
    u32 = lambda a: struct.unpack("<I", proc.read(a, 4))[0]   # noqa: E731
    pe = base + u32(base + 0x3C)
    rva = u32(pe + 0x78)                       # PE32 optional header, data directory 0
    if not rva:
        return {}
    d = base + rva
    n_names, funcs, names, ords = u32(d + 0x18), base + u32(d + 0x1C), base + u32(d + 0x20), base + u32(d + 0x24)
    name_rvas = struct.unpack(f"<{n_names}I", proc.read(names, 4 * n_names))
    ordinals = struct.unpack(f"<{n_names}H", proc.read(ords, 2 * n_names))
    out = {}
    for rv, o in zip(name_rvas, ordinals):
        raw = proc.read(base + rv, 128)
        out[raw.split(b"\0")[0].decode("latin-1")] = base + u32(funcs + 4 * o)
    return out


class Objects:
    def __init__(self, proc, core: str = "Core.dll"):
        self.proc = proc
        ex = exports(proc, core)
        self.objects_at, self.names_at = ex.get(EXPORT_OBJECTS), ex.get(EXPORT_NAMES)
        self.ok = bool(self.objects_at and self.names_at)
        self.layout: dict = {}
        self.error = None if self.ok else "Core.dll exports not found"
        self._names: dict[int, str] = {}
        if self.ok:
            try:
                self._learn_names()
                self._learn_objects()
            except (ValueError, OSError, struct.error) as e:
                self.ok, self.error = False, str(e)

    # -- reading ---------------------------------------------------------------------------------
    def u32(self, a: int) -> int:
        return struct.unpack("<I", self.proc.read(a, 4))[0]

    def table(self, at: int) -> list[int]:
        data, num = self.u32(at), self.u32(at + 4)
        if not data or not 0 < num < 4_000_000:
            return []
        return list(struct.unpack(f"<{num}I", self.proc.read(data, 4 * num)))

    def name(self, index: int) -> str:
        if index in self._names:
            return self._names[index]
        try:
            entry = self.u32(self.u32(self.names_at) + 4 * index)
            raw = self.proc.read(entry + self.layout["name_text"], 64)
        except (OSError, KeyError):
            return ""
        s = raw.decode("utf-16-le", "replace").split("\0")[0] if self.layout.get("name_wide") \
            else raw.split(b"\0")[0].decode("latin-1")
        self._names[index] = s
        return s

    # -- working out the layout ------------------------------------------------------------------
    def _learn_names(self):
        first = self.u32(self.u32(self.names_at))           # Names[0], always "None"
        raw = self.proc.read(first, 48)
        for o in range(0, 32):               # not always aligned (XIII: a flag byte, then the text at 13)
            if raw[o:o + 5] == b"None\0":
                self.layout.update(name_text=o, name_wide=False)
                return
            if raw[o:o + 10] == "None\0".encode("utf-16-le"):
                self.layout.update(name_text=o, name_wide=True)
                return
        raise ValueError("FName table: no 'None' entry")

    def headers(self) -> dict[int, bytes]:
        out = {}
        for addr in self.table(self.objects_at):
            if addr:
                try:
                    out[addr] = self.proc.read(addr, HEADER)
                except OSError:
                    pass
        return out

    def _learn_objects(self):
        heads = self.headers()
        sample = list(heads.items())[:3000]
        n_names = self.u32(self.names_at + 4)
        word = lambda h, o: struct.unpack_from("<I", h, o)[0]   # noqa: E731
        # Name: an index into the name table that varies a lot (the object's own index doesn't). Other
        # fields can look like that too (a linker index), so each candidate is confirmed by the class
        # test below: the class of an object's class must be named "Class".
        cands = []
        for o in range(0, HEADER, 4):
            vals = [word(h, o) for _, h in sample]
            ok = sum(1 for v in vals if 0 < v < n_names)
            if ok > 0.9 * len(vals) and len(set(vals)) > 0.3 * len(vals):
                own = sum(1 for k, (a, h) in enumerate(sample) if word(h, o) == k)
                if own < 0.5 * len(vals):
                    cands.append(o)
        tried = sample[:400]
        for best in cands:
            for o in range(0, HEADER, 4):
                if o == best:
                    continue
                hits = 0
                for a, h in tried:
                    c = word(h, o)
                    if c in heads:
                        cc = word(heads[c], o)
                        if cc in heads and self.name(word(heads[cc], best)) == "Class":
                            hits += 1
                if hits > 0.75 * len(tried):
                    self.layout.update(obj_name=best, obj_class=o)
                    break
            if "obj_class" in self.layout:
                break
        else:
            raise ValueError(f"UObject: name/class fields not found (name candidates {cands})")
        # Outer: a pointer to another object for most, none for packages.
        best, cls = self.layout["obj_name"], self.layout["obj_class"]
        is_pk = [self.name(word(heads.get(word(h, cls), b"\0" * HEADER), best)) == "Package" for _, h in sample]
        pk = [h for (_, h), y in zip(sample, is_pk) if y]
        rest = [h for (_, h), y in zip(sample, is_pk) if not y]
        # The linker pointer passes the same test, so of the candidates take the one whose targets
        # aren't linkers.
        def linkers(o):
            tg = [heads.get(word(h, o)) for h in rest[:300]]
            return sum(1 for t in tg if t and self.name(word(heads.get(word(t, cls), b"\0" * HEADER), best))
                       .startswith("Linker"))
        cands = [o for o in range(0, HEADER, 4) if o not in (best, cls) and pk and rest
                 and all(word(h, o) == 0 for h in pk) and sum(1 for h in rest if word(h, o) in heads) > 0.9 * len(rest)]
        if cands:
            self.layout["obj_outer"] = min(cands, key=linkers)

    # -- looking things up -----------------------------------------------------------------------
    def describe(self, heads: dict[int, bytes] | None = None) -> list[tuple[int, str, str, str]]:
        """Every object as (address, name, class name, outer name)."""
        heads = heads or self.headers()
        n, c, o = self.layout["obj_name"], self.layout["obj_class"], self.layout.get("obj_outer")
        out = []
        for a, h in heads.items():
            w = lambda off: struct.unpack_from("<I", h, off)[0]   # noqa: E731
            cl = heads.get(w(c))
            ou = heads.get(w(o)) if o is not None else None
            out.append((a, self.name(w(n)), self.name(struct.unpack_from("<I", cl, n)[0]) if cl else "",
                        self.name(struct.unpack_from("<I", ou, n)[0]) if ou else ""))
        return out
