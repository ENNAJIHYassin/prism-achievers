# SPDX-License-Identifier: GPL-3.0-or-later
import struct
import unittest

from prism.readers import unreal_objects as U


class FakeUnreal:
    """A process with a Core.dll exporting GObjObjects / FName::Names, laid out like Unreal Engine 2:
    UObject {vtbl, index, hashnext, stateframe, linker, linkerindex, outer, flags, name, class};
    FNameEntry {index, flags, hashnext, char text[]}."""

    BASE = 0x10100000

    def __init__(self, wide=False, text_at=12):
        self.text_at = text_at
        self.mem = bytearray(0x400000)
        self.top = 0x200000
        self.names, self.objs = [], []
        self.wide = wide
        for n in ["None", "Core", "Object", "Class", "Package", "Engine", "Actor", "Pawn", "XIIIPlayerPawn",
                  "Health", "IntProperty", "Level0", "LinkerLoad", "Linker0"] + [f"N{i}" for i in range(200)]:
            self.names.append(n)

    # memory
    def alloc(self, n):
        a, self.top = self.top, self.top + ((n + 15) & ~15)
        return a

    def w(self, a, fmt, *v):
        struct.pack_into(fmt, self.mem, a - self.BASE, *v)

    def put(self, a, b):
        self.mem[a - self.BASE:a - self.BASE + len(b)] = b

    def read(self, a, n):
        o = a - self.BASE
        if o < 0 or o + n > len(self.mem):
            raise OSError("bad read")
        return bytes(self.mem[o:o + n])

    def module_base(self, name):
        return self.BASE if name.lower() == "core.dll" else None

    def build(self):
        A = lambda r: self.BASE + r      # noqa: E731
        name_ix = {n: i for i, n in enumerate(self.names)}
        entries = []
        for i, n in enumerate(self.names):
            e = A(self.alloc(64))
            text = (n + "\0").encode("utf-16-le" if self.wide else "latin-1")
            self.w(e, "<III", i, 0, 0)
            self.put(e + self.text_at - 1, b"\xff")
            self.put(e + self.text_at, text)
            entries.append(e)
        objs = []                                         # (name, class name, outer name)

        def obj(name, cls, outer):
            a = A(self.alloc(0x80))
            objs.append([a, name, cls, outer])
            return a
        obj("Core", "Package", None)
        obj("Class", "Class", "Core")
        obj("Package", "Class", "Core")
        obj("Object", "Class", "Core")
        obj("IntProperty", "Class", "Core")
        obj("Engine", "Package", None)
        obj("LinkerLoad", "Class", "Core")
        self.linker = obj("Linker0", "LinkerLoad", "Core")
        for k in ("Actor", "Pawn", "XIIIPlayerPawn"):
            obj(k, "Class", "Engine")
        obj("Health", "IntProperty", "Pawn")
        for i in range(200):
            obj(f"N{i}", "XIIIPlayerPawn" if i % 7 == 0 else "Object", "Engine")
        obj("Level0", "Object", "Engine")
        addr_of = {}
        for a, n, c, o in objs:
            addr_of.setdefault(n, a) if c in ("Class", "Package") else None
        for k, (a, n, c, o) in enumerate(objs):
            linker = self.linker if c != "Package" else 0           # XIII: a linker pointer at 0x10
            self.w(a, "<10I", 0xDEAD, k, 0, 0, linker, 0, addr_of[o] if o else 0, 0, name_ix[n], addr_of[c])
        table = A(self.alloc(4 * len(objs)))
        self.w(table, f"<{len(objs)}I", *[o[0] for o in objs])
        ntable = A(self.alloc(4 * len(entries)))
        self.w(ntable, f"<{len(entries)}I", *entries)
        g_objs, g_names = A(self.alloc(12)), A(self.alloc(12))
        self.w(g_objs, "<III", table, len(objs), len(objs))
        self.w(g_names, "<III", ntable, len(entries), len(entries))
        # PE header with an export directory naming the two tables
        self.w(self.BASE + 0x3C, "<I", 0x80)
        exp = self.alloc(0x40) - 0
        syms = [U.EXPORT_NAMES, U.EXPORT_OBJECTS]               # sorted, as in a real export table
        strs = [self.alloc(128) for _ in syms]
        for r, s in zip(strs, syms):
            self.put(A(r), s.encode() + b"\0")
        funcs, names, ords = self.alloc(8), self.alloc(8), self.alloc(4)
        self.w(A(funcs), "<II", g_names - self.BASE, g_objs - self.BASE)
        self.w(A(names), "<II", *strs)
        self.w(A(ords), "<HH", 0, 1)
        self.w(self.BASE + 0x80 + 0x78, "<I", exp)
        self.w(A(exp) + 0x18, "<IIII", 2, funcs, names, ords)
        self.addr_of = addr_of
        return self


class Layout(unittest.TestCase):
    def check(self, fake):
        o = U.Objects(fake.build())
        self.assertTrue(o.ok, o.error)
        self.assertEqual(o.layout["obj_name"], 0x20)
        self.assertEqual(o.layout["obj_class"], 0x24)
        self.assertEqual(o.layout.get("obj_outer"), 0x18)
        rows = o.describe()
        self.assertIn(("Health", "IntProperty", "Pawn"), [r[1:] for r in rows])
        self.assertEqual(sum(1 for r in rows if r[2] == "XIIIPlayerPawn"), 29)

    def test_ansi_names(self):
        self.check(FakeUnreal())

    def test_xiii_names(self):
        # XIII's FNameEntry: index, flags, hash next, a 0xFF byte, then the text at offset 13.
        self.check(FakeUnreal(text_at=13))

    def test_wide_names(self):
        self.check(FakeUnreal(wide=True))

    def test_no_core(self):
        class Nothing:
            def module_base(self, name):
                return None
        o = U.Objects(Nothing())
        self.assertFalse(o.ok)
        self.assertTrue(o.error)


if __name__ == "__main__":
    unittest.main()
