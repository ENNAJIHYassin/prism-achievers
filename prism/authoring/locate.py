# SPDX-License-Identifier: GPL-3.0-or-later
"""Find a game's objects from a known memory layout (e.g. published memory notes).

Instead of hunting values one by one, describe the game's objects once:
  objects: which object points to which (links) and where each field sits (fields)
  anchor:  a few fields of one object the player can read off the screen
Then:
  1. fingerprint scan: find the anchor object by its fields' values together
     (e.g. ammo = 24 and, 12 bytes further, lives = 3)
  2. climb to the root object through the known links, and cross-check the root's
     other links (e.g. its player object must hold a sensible health value)
  3. find pointer paths from the game's .exe to the root object
  4. every field of every object then gets a full path for the live tracker
Read-only, like everything else here. Needs numpy (set creators only).
"""

from __future__ import annotations

import math
import struct

from prism.authoring import hunter
from prism.core import memreader
from prism.core import safe_expr
from prism.authoring.hunter import np, _chunks

FMT = {"u8": "<B", "u16": "<H", "u32": "<I", "i32": "<i", "f32": "<f", "f64": "<d"}


def _h(v) -> int:
    return int(v, 0) if isinstance(v, str) else int(v)


def object_chains(layout: dict) -> dict[str, list[int]]:
    """For each object: the link offsets to follow from the root object to reach it."""
    objs = layout["objects"]
    chains = {layout["root"]: []}
    queue = [layout["root"]]
    while queue:
        name = queue.pop(0)
        for child, off in objs[name].get("links", {}).items():
            if child not in chains:
                chains[child] = chains[name] + [_h(off)]
                queue.append(child)
    return chains


def field_paths(layout: dict, root_path: dict) -> dict[str, dict]:
    """Full tracker paths for every field, given a path that ends AT the root object."""
    chains = object_chains(layout)
    out = {}
    base_offs = list(root_path["offsets"])
    for obj, spec in layout["objects"].items():
        chain = chains.get(obj)
        if chain is None:
            continue
        for fname, (foff, ftype) in spec.get("fields", {}).items():
            steps = chain + [_h(foff)]
            # The root path's last offset lands ON the root object (no dereference), so the
            # first step is added to it; every later step comes after following a pointer.
            offs = base_offs[:-1] + [base_offs[-1] + steps[0]] + steps[1:]
            out[fname] = {"module": root_path["module"], "offsets": offs, "type": ftype}
    return out


def _read(proc, addr, t):
    fmt = FMT[t]
    try:
        return struct.unpack(fmt, proc.read(addr, struct.calcsize(fmt)))[0]
    except (OSError, struct.error):
        return None


def _deref(proc, addr):
    try:
        return proc.read_pointer(addr)
    except (OSError, struct.error):
        return None


def find_anchor(proc, layout: dict, values: dict) -> list[int]:
    """Object bases whose anchor fields all hold the given values (all 32-bit fields)."""
    hunter.require_numpy()
    obj = layout["anchor"]["object"]
    fields = layout["objects"][obj]["fields"]
    names = list(values)
    offs = [_h(fields[n][0]) for n in names]
    base_off = min(offs)
    rel = [(o - base_off) // 4 for o in offs]
    span = max(rel)
    want = [int(values[n]) for n in names]
    found = []
    for addr, data in _chunks(proc, sorted(proc.regions())):
        usable = len(data) - len(data) % 4
        arr = np.frombuffer(data[:usable], dtype="<u4")
        if len(arr) <= span:
            continue
        n = len(arr) - span
        mask = np.ones(n, dtype=bool)
        for r, w in zip(rel, want):
            mask &= arr[r:r + n] == w
        idx = np.nonzero(mask)[0]
        found.extend(int(addr + i * 4 - base_off) for i in idx)
    return found


def check_object(proc, layout: dict, name: str, base: int) -> bool:
    """Do this object's sanity rules hold at `base`? (e.g. 0 <= health <= max health)"""
    for rule in layout["objects"][name].get("checks", []):
        vals = {}
        for f in rule["fields"]:
            off, t = layout["objects"][name]["fields"][f]
            vals[f] = _read(proc, base + _h(off), t)
            if vals[f] is None or (isinstance(vals[f], float) and not math.isfinite(vals[f])):
                return False
        try:
            if not safe_expr.evaluate(rule["expr"], vals):
                return False
        except (ArithmeticError, KeyError, TypeError, ValueError):
            return False
    return True


def find_roots(proc, layout: dict, anchor_bases: list[int]) -> list[tuple[int, int]]:
    """Climb from anchor objects to the root through the known link, cross-checking siblings.

    Returns [(root_address, score)], best first. Each of the root's other links scores 1 if it
    points at readable memory and 2 more if the object there passes its checks.
    """
    hunter.require_numpy()
    root = layout["root"]
    anchor = layout["anchor"]["object"]
    chain = object_chains(layout)[anchor]
    if len(chain) != 1:
        raise ValueError("anchor must be linked directly from the root")
    link = chain[0]
    psize = proc.pointer_size
    pdt = np.dtype("<u4" if psize == 4 else "<u8")
    targets = np.array(sorted(set(anchor_bases)), dtype=np.uint64)
    if not len(targets):
        return []
    holders = []
    for addr, data in _chunks(proc, sorted(proc.regions())):
        usable = len(data) - len(data) % psize
        arr = np.frombuffer(data[:usable], dtype=pdt).astype(np.uint64)
        idx = np.nonzero(np.isin(arr, targets))[0]
        holders.extend(int(addr + i * psize) for i in idx)
    results = []
    for loc in holders:
        r = loc - link
        score = 0
        for sib, off in layout["objects"][root].get("links", {}).items():
            if sib == anchor:
                continue
            p = _deref(proc, r + _h(off))
            if not p or _read(proc, p, "u32") is None:
                continue
            score += 1                     # points at real memory
            if layout["objects"][sib].get("checks") and check_object(proc, layout, sib, p):
                score += 2                 # and the object there makes sense
        results.append((r, score))
    results.sort(key=lambda t: -t[1])
    return results


def read_all(proc, paths: dict[str, dict]) -> dict:
    """Current value of every field (None where unreadable)."""
    vals = {}
    for name, p in paths.items():
        v = hunter.read_path_values(proc, [p], p["type"])[0]
        vals[name] = v
    return vals


# --------------------------------------------------------------------------
# When part of the layout differs on this build: find that object near the ones that work.

def object_bases(proc, layout: dict, root: int) -> dict[str, int | None]:
    """Address of every object, following the layout's links from the root object."""
    out = {}
    for name, chain in object_chains(layout).items():
        addr = root
        for off in chain:
            addr = _deref(proc, addr + off) if addr else None
        out[name] = addr
    return out


def objects_status(proc, layout: dict, root: int) -> dict[str, bool]:
    """Which objects check out at their layout position. Objects with no rules count as unknown (False)."""
    bases = object_bases(proc, layout, root)
    status = {}
    for name, base in bases.items():
        spec = layout["objects"][name]
        if name in (layout["root"], layout["anchor"]["object"]):
            status[name] = True
        elif not base or not spec.get("checks"):
            status[name] = False
        else:
            status[name] = check_object(proc, layout, name, base)
    return status


def _region_index(proc):
    regs = sorted(proc.regions())
    starts = np.array([s for s, _ in regs], dtype=np.uint64)
    ends = np.array([s + n for s, n in regs], dtype=np.uint64)
    return starts, ends


def _read_block(proc, addr: int, size: int) -> bytes | None:
    """Exact bytes, or None if any part is unreadable."""
    pieces = hunter._read_robust(proc, addr, size)
    if len(pieces) == 1 and pieces[0][0] == addr and len(pieces[0][1]) == size:
        return pieces[0][1]
    return None


def neighbours(proc, seeds: dict[str, int], span: int = 0x2800) -> dict[int, list[tuple[str, int]]]:
    """Objects that the seed objects point to: {object address: [(seed name, link offset), ...]}."""
    starts, ends = _region_index(proc)
    pdt = np.dtype("<u4" if proc.pointer_size == 4 else "<u8")
    out: dict[int, list[tuple[str, int]]] = {}
    for name, base in seeds.items():
        if not base:
            continue
        buf = bytearray(span)                      # keep offsets right even if some pages are missing
        for a, d in hunter._read_robust(proc, base, span):
            buf[a - base:a - base + len(d)] = d
        data = bytes(buf)
        arr = np.frombuffer(data[:len(data) - len(data) % pdt.itemsize], dtype=pdt).astype(np.uint64)
        i = np.searchsorted(starts, arr, side="right") - 1
        ok = (i >= 0) & (arr % 4 == 0)
        ok &= arr < ends[np.clip(i, 0, None)]
        for k in np.nonzero(ok)[0]:
            out.setdefault(int(arr[k]), []).append((name, int(k) * pdt.itemsize))
    return out


class Probe:
    """A small value hunt over the objects next to the ones we already found.

    Every candidate is (object, offset), so a hit tells us the object's link and how far
    its fields moved compared to the layout notes.
    """

    def __init__(self, proc, nodes: list[int], type_name: str, lo: float, hi: float, span: int = 0x2000):
        self.proc, self.nodes, self.type, self.span = proc, np.array(nodes, dtype=np.uint64), type_name, span
        self.dt = np.dtype("<f4" if type_name == "f32" else "<u4")
        vals, ok = self._snap()
        with np.errstate(invalid="ignore"):
            self.mask = ok[:, None] & (vals >= lo) & (vals <= hi)
        if type_name == "f32":
            self.mask &= np.isfinite(vals)
        self.vals, self.history = vals, []

    def _snap(self):
        rows, ok = [], []
        for a in self.nodes:
            b = _read_block(self.proc, int(a), self.span)
            ok.append(b is not None)
            rows.append(np.frombuffer(b or bytes(self.span), dtype=self.dt))
        return np.vstack(rows), np.array(ok)

    @property
    def count(self) -> int:
        return int(self.mask.sum())

    def step(self, op: str) -> int:
        new, ok = self._snap()
        with np.errstate(invalid="ignore"):
            hit = {"+": new > self.vals, "-": new < self.vals, "=": new == self.vals}[op]
        self.history.append((self.mask, self.vals))
        self.mask = self.mask & ok[:, None] & hit
        self.vals = new
        return self.count

    def undo(self) -> None:
        if self.history:
            self.mask, _ = self.history.pop()
            self.vals, _ = self._snap()

    def candidates(self) -> list[tuple[int, int, float]]:
        """(object address, offset inside it, current value) for every survivor."""
        r, c = np.nonzero(self.mask)
        return [(int(self.nodes[i]), int(j) * 4, self.vals[i, j].item()) for i, j in zip(r, c)]


def apply_probe(layout: dict, obj: str, parent: str, link: int, shift: int) -> dict:
    """Copy of the layout with `obj` linked from `parent` at `link`, and its fields moved by `shift`."""
    import copy
    new = copy.deepcopy(layout)
    for spec in new["objects"].values():
        spec.get("links", {}).pop(obj, None)
    new["objects"].setdefault(parent, {}).setdefault("links", {})[obj] = hex(link)
    fields = new["objects"][obj]["fields"]
    for k, (off, t) in fields.items():
        fields[k] = [hex(_h(off) + shift), t]
    return new


def drop_objects(layout: dict, names: set[str]) -> dict:
    """Copy of the layout without these objects (and anything only reachable through them)."""
    import copy
    new = copy.deepcopy(layout)
    for n in names:
        new["objects"].pop(n, None)
        for spec in new["objects"].values():
            spec.get("links", {}).pop(n, None)
    reach = set(object_chains(new))
    new["objects"] = {k: v for k, v in new["objects"].items() if k in reach}
    return new
