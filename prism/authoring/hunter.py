# SPDX-License-Identifier: GPL-3.0-or-later
"""Find where a game keeps a value, and a pointer path to it that survives restarts.

Used by `python -m prism tracker hunt`. This is an authoring tool for people writing
achievement sets; players never need it. It needs numpy (pip install numpy).
Everything is read-only: nothing is ever written to the game.

Steps:
  1. ValueScan: search writable memory for the value the player sees, then
     narrow it down as the value changes in game.
  2. find_pointer_paths: work backwards from the address to a fixed location
     inside the game's .exe (or a DLL), through up to a few pointers.
  3. validate_paths: after the game restarts, keep only the paths that still
     lead to the right value.
"""

from __future__ import annotations

import math
import sys
import time
from struct import error as struct_error

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

from prism.core import memreader

CHUNK = 16 * 1024 * 1024
DTYPES = {"u8": "<u1", "i8": "<i1", "u16": "<u2", "i16": "<i2", "u32": "<u4", "i32": "<i4",
          "u64": "<u8", "i64": "<i8", "f32": "<f4", "f64": "<f8"}
FLOAT_TOLERANCE = 0.5


def require_numpy() -> None:
    if np is None:
        raise SystemExit(f"The hunt tool needs numpy, which this Python doesn't have:\n  {sys.executable}\n"
                         f"Install it with:  \"{sys.executable}\" -m pip install numpy")


PAGE = 4096


def _read_robust(proc, start: int, size: int) -> list[tuple[int, bytes]]:
    """Read a block; if that fails, read it page by page and return the readable pieces.

    On Windows a large read fails completely if any single page inside it was released
    by the game a moment ago. Without this, one missing page would lose a whole block.
    """
    try:
        return [(start, proc.read(start, size))]
    except memreader.ProcessGone:
        raise
    except OSError:
        pass
    if size <= PAGE:
        return []
    pieces, cur_start, cur = [], None, []
    first = start - start % PAGE
    for page in range(first, start + size, PAGE):
        lo, hi = max(page, start), min(page + PAGE, start + size)
        try:
            data = proc.read(lo, hi - lo)
        except memreader.ProcessGone:
            raise
        except OSError:
            data = None
        if data is not None and len(data) == hi - lo:
            if cur_start is None:
                cur_start = lo
            cur.append(data)
        elif cur:
            pieces.append((cur_start, b"".join(cur)))
            cur_start, cur = None, []
    if cur:
        pieces.append((cur_start, b"".join(cur)))
    return pieces


def _chunks(proc, regions):
    """Yield (address, bytes) for readable pieces of the given regions."""
    for start, size in regions:
        off = 0
        while off < size:
            n = min(CHUNK, size - off)
            yield from _read_robust(proc, start + off, n)
            off += n


def _matches(arr, value, type_name):
    if type_name.startswith("f"):
        return np.isfinite(arr) & (np.abs(arr - value) < FLOAT_TOLERANCE)
    return arr == value


def _parse(value: str, type_name: str):
    return float(value) if type_name.startswith("f") else int(value, 0)


class ValueScan:
    """Narrow down where a value lives, like Cheat Engine's First/Next Scan.

    Two kinds of first scan:
      * exact value  (first_scan(3))   - when you know the number the game stores
      * unknown value (first_scan_unknown()) - snapshot everything, then describe
        what happened instead: increased / decreased / unchanged / changed.

    Direction is learned per spot: many games store the opposite of what the screen
    shows (damage taken instead of health left), so the first "went up" decides, for
    each spot, whether it moves with the screen (+1) or against it (-1). After that,
    each spot must stay consistent with itself.
    """

    SWITCH_TO_LIST = 5_000_000  # below this many candidates, track individual addresses

    def __init__(self, proc, type_name: str = "u32"):
        require_numpy()
        self.proc = proc
        self.type_name = type_name
        self.dtype = np.dtype(DTYPES[type_name])
        self.size = self.dtype.itemsize
        self.regions = []
        self.snap = None   # snapshot mode: list of dicts per region
        self.lst = None    # list mode: dict of arrays
        self._undo = None
        self.stats = ""
        self.unreadable_kept = 0

    # ---------------------------------------------------------------- helpers
    def _region_values(self, start, size):
        """Read one region as (values, readable) arrays; unreadable pages are marked, not lost."""
        n = size // self.size
        vals = np.zeros(n, dtype=self.dtype)
        readable = np.zeros(n, dtype=bool)
        for addr, data in _chunks(self.proc, [(start, n * self.size)]):
            i = (addr - start) // self.size
            usable = len(data) - len(data) % self.size
            arr = np.frombuffer(data[:usable], dtype=self.dtype)
            vals[i:i + len(arr)] = arr
            readable[i:i + len(arr)] = True
        return vals, readable

    def _judge(self, new, old, sign, op, value):
        """(passed, new_sign) for every spot, where both reads worked."""
        with np.errstate(invalid="ignore"):
            up, down = new > old, new < old
        if op == "exact":
            return _matches(new, value, self.type_name), sign
        if op == "same":
            return new == old, sign
        if op == "changed":
            return up | down, sign
        if op not in ("inc", "dec"):
            raise ValueError(op)
        with_screen, against = (up, down) if op == "inc" else (down, up)
        passed = ((sign == 1) & with_screen) | ((sign == -1) & against) | ((sign == 0) & (up | down))
        learned = np.where(with_screen, 1, -1).astype(np.int8)
        return passed, np.where(sign == 0, learned, sign).astype(np.int8)

    @property
    def count(self) -> int:
        if self.snap is not None:
            return int(sum(int(r["mask"].sum()) for r in self.snap))
        return len(self.lst["addr"]) if self.lst else 0

    @property
    def addresses(self):
        if self.snap is not None:
            self._to_list()
        return self.lst["addr"] if self.lst else np.empty(0, dtype=np.uint64)

    def sign_of(self, address: int) -> int:
        """+1 if this spot moves with the screen, -1 if against it, 0 if not learned yet."""
        if not self.lst:
            return 0
        i = np.searchsorted(self.lst["addr"], np.uint64(address))
        if i < len(self.lst["addr"]) and int(self.lst["addr"][i]) == address:
            return int(self.lst["sign"][i])
        return 0

    def _timed_regions(self):
        t0 = time.monotonic()
        self.regions = self.proc.regions()
        return t0, time.monotonic()

    def _finish_stats(self, t0, t1):
        total_mb = sum(sz for _, sz in self.regions) / 2**20
        self.stats = (f"{len(self.regions)} memory regions, {total_mb:,.0f} MB; "
                      f"listing {t1 - t0:.1f}s, total {time.monotonic() - t0:.1f}s")

    # ---------------------------------------------------------------- first scans
    def first_scan(self, value) -> int:
        value = _parse(str(value), self.type_name)
        t0, t1 = self._timed_regions()
        found, vals = [], []
        for addr, data in _chunks(self.proc, self.regions):
            usable = len(data) - len(data) % self.size
            arr = np.frombuffer(data[:usable], dtype=self.dtype)
            idx = np.nonzero(_matches(arr, value, self.type_name))[0]
            if idx.size:
                found.append(np.uint64(addr) + idx.astype(np.uint64) * np.uint64(self.size))
                vals.append(arr[idx])
        addr = np.concatenate(found) if found else np.empty(0, dtype=np.uint64)
        n = len(addr)
        self.snap = None
        self.lst = {"addr": addr, "last": np.concatenate(vals) if vals else np.empty(0, dtype=self.dtype),
                    "ok": np.ones(n, bool), "miss": np.zeros(n, np.int32), "sign": np.ones(n, np.int8)}
        self._finish_stats(t0, t1)
        return self.count

    def first_scan_unknown(self) -> int:
        """Remember every value in writable memory, without knowing which one we want."""
        t0, t1 = self._timed_regions()
        self.snap, self.lst = [], None
        for start, size in self.regions:
            vals, readable = self._region_values(start, size)
            if readable.any():
                self.snap.append({"start": start, "vals": vals, "mask": readable.copy(), "ok": readable,
                                  "sign": np.zeros(len(vals), np.int8)})
        self._finish_stats(t0, t1)
        return self.count

    # ---------------------------------------------------------------- narrowing
    def step(self, op: str, value=None) -> int:
        """op: exact (with value), inc, dec, same, changed."""
        if value is not None:
            value = _parse(str(value), self.type_name)
        self.unreadable_kept = 0
        if self.snap is not None:
            self._undo = ("snap", [{k: (v.copy() if hasattr(v, "copy") else v) for k, v in r.items()}
                                   for r in self.snap])
            new_snap = []
            for r in self.snap:
                new, new_ok = self._region_values(r["start"], len(r["vals"]) * self.size)
                both = r["ok"] & new_ok
                passed, sign = self._judge(new, r["vals"], r["sign"], op, value)
                if op == "exact":
                    both = new_ok
                passed = np.where(both, passed, True)   # unreadable now: keep, decide next time
                sign = np.where(both, sign, r["sign"]).astype(np.int8)
                self.unreadable_kept += int((r["mask"] & ~both).sum())
                mask = r["mask"] & passed
                if mask.any():
                    new_snap.append({"start": r["start"], "vals": np.where(new_ok, new, r["vals"]),
                                     "mask": mask, "ok": new_ok | r["ok"], "sign": sign})
            self.snap = new_snap
            if self.count <= self.SWITCH_TO_LIST:
                self._to_list()
            return self.count
        L = self.lst
        self._undo = ("list", {k: v.copy() for k, v in L.items()})
        new, ok = self.current_values()
        both = ok & L["ok"] if op != "exact" else ok
        passed, sign = self._judge(new, L["last"], L["sign"], op, value)
        miss = np.where(ok, 0, L["miss"] + 1)
        keep = np.where(both, passed, True) & (miss < 3)   # unreadable 3 times in a row: give up
        self.unreadable_kept = int((~ok & keep).sum())
        self.lst = {"addr": L["addr"][keep], "last": np.where(ok, new, L["last"])[keep],
                    "ok": (ok | L["ok"])[keep], "miss": miss[keep],
                    "sign": np.where(both, sign, L["sign"]).astype(np.int8)[keep]}
        return self.count

    def _to_list(self):
        parts = {"addr": [], "last": [], "ok": [], "sign": []}
        for r in self.snap:
            idx = np.nonzero(r["mask"])[0]
            parts["addr"].append(np.uint64(r["start"]) + idx.astype(np.uint64) * np.uint64(self.size))
            parts["last"].append(r["vals"][idx])
            parts["ok"].append(r["ok"][idx])
            parts["sign"].append(r["sign"][idx])
        empty = {"addr": np.empty(0, np.uint64), "last": np.empty(0, self.dtype),
                 "ok": np.empty(0, bool), "sign": np.empty(0, np.int8)}
        self.lst = {k: (np.concatenate(v) if v else empty[k]) for k, v in parts.items()}
        self.lst["miss"] = np.zeros(len(self.lst["addr"]), np.int32)
        self.snap = None

    # Backwards-compatible names
    def next_scan(self, value) -> int:
        return self.step("exact", value)

    def keep_unchanged(self) -> int:
        return self.step("same")

    def undo(self) -> int:
        if self._undo is not None:
            kind, data = self._undo
            if kind == "snap":
                self.snap, self.lst = data, None
            else:
                self.snap, self.lst = None, data
            self._undo = None
        return self.count

    # ---------------------------------------------------------------- inspection
    def current_values(self):
        """Read the current value at every candidate address (list mode)."""
        addrs = self.lst["addr"] if self.lst else np.empty(0, np.uint64)
        vals = np.zeros(len(addrs), dtype=self.dtype)
        ok = np.zeros(len(addrs), dtype=bool)
        if not len(addrs):
            return vals, ok
        for start, size in self.regions:
            lo = np.searchsorted(addrs, np.uint64(start), "left")
            hi = np.searchsorted(addrs, np.uint64(start + size), "left")
            i = lo
            while i < hi:
                chunk_start = int(addrs[i]) - (int(addrs[i]) - start) % CHUNK
                chunk_end = min(chunk_start + CHUNK, start + size)
                j = np.searchsorted(addrs, np.uint64(chunk_end), "left")
                for seg_start, data in _read_robust(self.proc, chunk_start, chunk_end - chunk_start):
                    s_lo = np.searchsorted(addrs, np.uint64(seg_start), "left", )
                    s_hi = np.searchsorted(addrs, np.uint64(seg_start + len(data)), "left")
                    s_lo, s_hi = max(int(s_lo), i), min(int(s_hi), int(j))
                    if s_lo >= s_hi:
                        continue
                    buf = np.frombuffer(data, dtype=np.uint8)
                    offs = (addrs[s_lo:s_hi] - np.uint64(seg_start)).astype(np.int64)
                    keep = offs + self.size <= len(buf)
                    idx = np.arange(s_lo, s_hi)[keep]
                    if idx.size:
                        raw = np.stack([buf[offs[keep] + k] for k in range(self.size)], axis=1)
                        vals[idx] = raw.copy().view(self.dtype).reshape(-1)
                        ok[idx] = True
                i = j
        return vals, ok

    def summary(self, limit: int = 8) -> str:
        """What the candidates hold right now: the most common values (list mode)."""
        if self.snap is not None or not self.lst or not len(self.lst["addr"]):
            return ""
        vals, ok = self.current_values()
        vals = vals[ok]
        if not len(vals):
            return ""
        uniq, cnt = np.unique(vals, return_counts=True)
        order = np.argsort(-cnt)[:limit]
        fmt = (lambda v: f"{float(v):g}") if self.type_name.startswith("f") else (lambda v: str(int(v)))
        return ", ".join(f"{fmt(uniq[i])} ({int(cnt[i])}x)" for i in order)


def find_pointer_paths(proc, target: int, max_level: int = 5, max_offset: int = 0x1000,
                       max_results: int = 200_000, frontier_cap: int = 200_000, prefer_module: str | None = None,
                       per_node: int = 512, max_expansion: int = 8_000_000, time_budget: float = 180.0,
                       _trace=None):
    """Reverse pointer scan: short chains from a module (static) location to `target`.

    Works one whole level at a time with numpy. Returns a list of dicts
    {"module", "offsets"}: offsets[0] is from the module base, and each later
    offset is added after following a pointer (the convention LiveGame uses).
    """
    require_numpy()
    psize = proc.pointer_size
    pdt = np.dtype("<u4" if psize == 4 else "<u8")
    regions = sorted(proc.regions())
    if not regions:
        return []
    starts = np.array([r[0] for r in regions], dtype=np.uint64)
    ends = np.array([r[0] + r[1] for r in regions], dtype=np.uint64)
    lo_bound, hi_bound = starts.min(), ends.max()

    # 1. Every pointer-sized value in writable memory that points into writable memory.
    locs_all, vals_all = [], []
    for addr, data in _chunks(proc, regions):
        usable = len(data) - len(data) % psize
        arr = np.frombuffer(data[:usable], dtype=pdt).astype(np.uint64)
        cand = np.nonzero((arr >= lo_bound) & (arr < hi_bound))[0]
        if not cand.size:
            continue
        v = arr[cand]
        r = np.searchsorted(starts, v, "right") - 1
        inside = (r >= 0) & (v < ends[np.clip(r, 0, None)])
        cand, v = cand[inside], v[inside]
        if cand.size:
            locs_all.append(np.uint64(addr) + cand.astype(np.uint64) * np.uint64(psize))
            vals_all.append(v)
    if not locs_all:
        return []
    locs = np.concatenate(locs_all)
    vals = np.concatenate(vals_all)
    order = np.argsort(vals, kind="stable")
    vals, locs = vals[order], locs[order]
    del locs_all, vals_all, order

    # 2. Static anchors: address ranges of the loaded .exe/.dll images.
    mods = sorted(proc.modules(), key=lambda m: m[1])
    mod_names = [m[0] for m in mods]
    mod_lo = np.array([m[1] for m in mods], dtype=np.uint64)
    mod_hi = np.array([m[1] + m[2] for m in mods], dtype=np.uint64)

    def module_of(addrs):
        i = np.searchsorted(mod_lo, addrs, "right") - 1
        ok = (i >= 0) & (addrs < mod_hi[np.clip(i, 0, None)])
        return np.where(ok, i, -1)

    # 3. Breadth-first, backwards from the target. Each level keeps, per node:
    #    loc (where the pointer lives), parent (index in the previous level), off (added after deref).
    m0 = module_of(np.array([target], dtype=np.uint64))
    levels = [{"loc": np.array([target], dtype=np.uint64), "parent": np.array([-1]),
               "off": np.array([0], dtype=np.uint64), "cost": np.array([0], dtype=np.uint64),
               "mod": m0, "expand": np.array([0])}]
    found = [(0, 0)] if m0[0] >= 0 else []   # (level, row) of static anchors
    deadline = time.monotonic() + time_budget

    for level in range(max_level):
        cur = levels[-1]
        rows = cur["expand"]
        if not len(rows) or time.monotonic() > deadline:
            break
        addrs = cur["loc"][rows]
        lo = np.searchsorted(vals, addrs - np.minimum(addrs, np.uint64(max_offset)), "left")
        hi = np.searchsorted(vals, addrs, "right")
        take = np.minimum((hi - lo).astype(np.int64), per_node)
        total = int(take.sum())
        if total > max_expansion:  # too wide: keep the closest pointers for each node
            take = np.minimum(take, max(1, max_expansion // max(1, len(addrs))))
            total = int(take.sum())
        if not total:
            break
        local = np.repeat(np.arange(len(addrs)), take)
        j = np.repeat(hi - take, take) + (np.arange(total) - np.repeat(np.cumsum(take) - take, take))
        parent = rows[local]
        new_loc = locs[j]
        new_off = cur["loc"][parent] - vals[j]
        new_cost = cur["cost"][parent] + new_off
        mod_idx = module_of(new_loc)

        static_ids = np.nonzero(mod_idx >= 0)[0]
        heap = np.nonzero(mod_idx < 0)[0]
        if heap.size:
            # one entry per location per depth (cheapest chain), then the cheapest frontier_cap
            heap = heap[np.argsort(new_cost[heap], kind="stable")]
            _, first_idx = np.unique(new_loc[heap], return_index=True)
            heap = heap[np.sort(first_idx)]
            heap = heap[np.argsort(new_cost[heap], kind="stable")][:frontier_cap]
        keep = np.concatenate([static_ids, heap]).astype(np.int64)
        lvl = {"loc": new_loc[keep], "parent": parent[keep], "off": new_off[keep],
               "cost": new_cost[keep], "mod": mod_idx[keep],
               "expand": np.arange(len(static_ids), len(keep))}
        levels.append(lvl)
        found.extend((level + 1, i) for i in range(len(static_ids)))
        if _trace is not None:
            hit = [hex(int(x)) for x in lvl["loc"][lvl["expand"]] if int(x) in _trace]
            print(f"  level {level + 1}: expanded {total:,}, static {len(static_ids):,}, "
                  f"frontier {len(heap):,}, chain nodes kept: {hit}")
        if len(found) >= max_results:
            break

    # 4. Rebuild each anchored chain into offsets.
    results, dedup = [], set()
    for lv, idx in found:
        L = levels[lv]
        loc = int(L["loc"][idx])
        mi = int(L["mod"][idx])
        name, base = mod_names[mi], int(mod_lo[mi])
        offs = []
        k, i = lv, idx
        while k > 0:
            offs.append(int(levels[k]["off"][i]))
            i = int(levels[k]["parent"][i])
            k -= 1
        key = (name, loc - base, *offs)
        if key not in dedup:
            dedup.add(key)
            results.append(key)

    paths = [{"module": p[0], "offsets": list(p[1:])} for p in results]
    return rank_paths(paths, prefer_module)[:max_results]


def rank_paths(paths: list[dict], prefer_module: str | None = None) -> list[dict]:
    """Most trustworthy first: the game's own .exe, then the smallest field offsets.

    Real struct fields sit near the start of an object; paths that only work because
    two objects happen to be allocated side by side jump across whole objects
    (bigger offsets). Then fewer pointer hops, then the smallest total.
    """
    def key(p):
        offs = p["offsets"]
        main = 0 if prefer_module and p["module"].lower() == prefer_module.lower() else 1
        return (main, max(offs[1:], default=0), len(offs), sum(offs[1:]))
    return sorted(paths, key=key)


def pick_diverse(paths: list[dict], n: int = 5) -> list[dict]:
    """Best path plus alternates that take different routes (different first hop)."""
    out, routes = [], set()
    for p in paths:
        route = (p["module"], p["offsets"][0], p["offsets"][1] if len(p["offsets"]) > 1 else None)
        if route in routes:
            continue
        routes.add(route)
        out.append(p)
        if len(out) == n:
            break
    return out


def read_path_values(proc, paths: list[dict], type_name: str) -> list:
    """Current value behind each path (None where the chain is broken or unreadable)."""
    out = []
    ptr_cache: dict[int, int | None] = {}
    bases: dict[str, int | None] = {}

    def read_ptr(addr):
        # Paths share their first steps, so each pointer is read once per check.
        if addr not in ptr_cache:
            try:
                ptr_cache[addr] = proc.read_pointer(addr)
            except memreader.ProcessGone:
                raise
            except (OSError, ValueError, OverflowError, struct_error):
                ptr_cache[addr] = None
        return ptr_cache[addr]

    for p in paths:
        mod = p["module"]
        if mod not in bases:
            bases[mod] = proc.module_base(mod)
        base = bases[mod]
        if base is None:
            out.append(None)
            continue
        offs = p["offsets"]
        addr = base + offs[0]
        for off in offs[1:]:
            ptr = read_ptr(addr)
            if not ptr:
                addr = None
                break
            addr = ptr + off
        if addr is None:
            out.append(None)
            continue
        try:
            v = proc.read_value(addr, type_name)
        except memreader.ProcessGone:
            raise
        except (OSError, ValueError, OverflowError, struct_error):
            v = None
        if v is not None and type_name.startswith("f") and not math.isfinite(v):
            v = None
        out.append(v)
    return out


def check_paths(paths: list[dict], before: list, after: list, answer: str, type_name: str) -> list[dict]:
    """Keep the paths whose value changed the way the player described.

    answer: '+', '-', '=' or an exact number. Each path carries "sign": +1 if the value
    moves with the screen, -1 if it moves against it (e.g. damage taken vs health).
    """
    keep = []
    exact = None
    if answer not in ("+", "-", "="):
        exact = _parse(answer, type_name)
    for p, b, a in zip(paths, before, after):
        if a is None or (b is None and exact is None):
            continue
        if exact is not None:
            ok = (abs(a - exact) < FLOAT_TOLERANCE) if type_name.startswith("f") else a == exact
        elif answer == "=":
            ok = a == b
        else:
            moved = 1 if a > b else -1 if a < b else 0
            want = (1 if answer == "+" else -1) * (p.get("sign") or 1)
            ok = moved == want
        if ok:
            keep.append(p)
    return keep


def validate_paths(proc, paths: list[dict], value, type_name: str) -> list[dict]:
    """Keep the paths that lead to `value` in this (possibly restarted) process."""
    value = _parse(str(value), type_name)
    keep = []
    ptr_cache: dict[int, int | None] = {}
    bases: dict[str, int | None] = {}

    def read_ptr(addr):
        # Paths share their first steps, so each pointer is read once per check.
        if addr not in ptr_cache:
            try:
                ptr_cache[addr] = proc.read_pointer(addr)
            except memreader.ProcessGone:
                raise
            except (OSError, ValueError, OverflowError):
                ptr_cache[addr] = None
        return ptr_cache[addr]

    for p in paths:
        mod = p["module"]
        if mod not in bases:
            bases[mod] = proc.module_base(mod)
        base = bases[mod]
        if base is None:
            continue
        offs = p["offsets"]
        addr = base + offs[0]
        for off in offs[1:]:
            ptr = read_ptr(addr)
            if not ptr:
                addr = None
                break
            addr = ptr + off
        if addr is None:
            continue
        try:
            got = proc.read_value(addr, type_name)
        except memreader.ProcessGone:
            raise
        except (OSError, ValueError, OverflowError, struct_error):
            continue
        if type_name.startswith("f"):
            if math.isfinite(got) and abs(got - value) < FLOAT_TOLERANCE:
                keep.append(p)
        elif got == value:
            keep.append(p)
    return keep
