# SPDX-License-Identifier: GPL-3.0-or-later
"""Doki Doki Literature Club (2017): what the achievements read, live from the game and from its
persistent file. Everything here comes from DDLC's own script (scripts.rpa, decompiled):

  persistent.playthrough   0 Act 1, 1 end of Act 1, 2 Act 2 (set by ch10), 3 Act 3, 4 Act 4
  persistent.clear[i]      the special scenes: 0, 1, 4 Natsuki; 2, 3, 5 Yuri; 6, 7, 8 Sayori; 9 Act 3
  persistent.clearall      every special scene seen (set in Act 4): the good ending
  persistent.monika_kill   Monika's file deleted in Act 3 (ch30_end)
  persistent.monika_reload one more each time you come back to Act 3 and hear her out (0 on the first visit); 5 = came back 5 times
  persistent.seen_eyes     the eyes scare after an Act 2 poem (1 in 6 per poem until seen)
  persistent.autoload      "postcredits_loop" once the final letter shows
  persistent.yuri_kill     Yuri's weekend: +1 per line up to 1440; +200 whenever the game restarts
  _seen_ever               labels run: ch30_<n> are Monika's Act 3 topics, ch30_noskip her
                           "...Are you trying to fast-forward?"
  store, poem game         progress 1..20 while writing (21 when done), s/n/yPointTotal, chapter,
                           ch1_choice (+5 to that girl's total in chapter 1 of Act 1)

The poem music (bgm/4.ogg) is 122.65 s long: past that it loops.
"""
from __future__ import annotations

import struct
import time

from prism.core import memreader
from prism.readers import renpy_live

SCENES = {"natsuki": (0, 1, 4), "yuri": (2, 3, 5), "sayori": (6, 7, 8)}
# Act 3's topics: ch30_1 .. ch30_56 without 14, 25 and 26 (never picked; 27 only after the colours poem)
TOPICS = [f"ch30_{n}" for n in range(1, 57) if n not in (14, 25, 26)]
POEM_WORDS = 20
PERFECT = 3 * POEM_WORDS            # every word worth 3 to her
POEM_LOOP_SECONDS = 123             # bgm/4.ogg: 122.65 s
FAST_POEM_SECONDS = 20
WEEKEND_END = 1440


def derive(get, seen) -> dict:
    """The values the set's rules use, from persistent data: `get(name)` a persistent field,
    `seen(labels)` the subset of labels the game has ever run."""
    clear = get("clear") or []
    clear = [bool(x) for x in clear] if isinstance(clear, list) else []
    out = {f"scenes_{girl}": sum(1 for i in idx if i < len(clear) and clear[i]) for girl, idx in SCENES.items()}
    act = get("playthrough")
    letter = get("autoload") == "postcredits_loop" or bool(seen(["postcredits_loop"]))
    out.update({
        "act": act if isinstance(act, int) else None,
        "clearall": 1 if get("clearall") else 0,
        "monika_deleted": 1 if get("monika_kill") else 0,
        "monika_reload": get("monika_reload") if isinstance(get("monika_reload"), int) else 0,
        "seen_eyes": 1 if get("seen_eyes") else 0,
        "final_letter": 1 if letter else 0,
        "true_ending": 1 if letter and get("clearall") else 0,
        "monika_topics": len(seen(TOPICS)),
        "tried_skip": 1 if seen(["ch30_noskip"]) else 0,
    })
    return out


def flat(path) -> dict | None:
    """The persistent file's values for the set (tracker source format "ddlc_persistent")."""
    from prism.readers import renpy_persistent
    try:
        p = renpy_persistent.read(path)
    except (OSError, ValueError, EOFError, Exception):   # mid-write or damaged: read again next change
        return None
    out = derive(p.get, lambda labels: [x for x in labels if x in p.seen])
    # Which deletion this is: Ren'Py records when each field last changed, so each playthrough's
    # deletion of Monika has its own time (the tracker counts distinct ones: 2-stocked).
    out["monika_deleted_at"] = p.changed.get("monika_kill") if p.get("monika_kill") else None
    return out


class Engine:
    """Live values. Reads the store and persistent each check; times poem sessions and watches
    Yuri's weekend across checks."""

    def __init__(self, proc, rp=None):
        self.ok, self.error = False, None
        self.rp = rp                 # tests pass a stand-in for renpy_live.Renpy
        self._proc, self._own, self._next_try = proc, None, 0.0
        if rp is not None:
            self.ok = True
        else:
            self._connect()
        self.values: dict = {}
        self._at = 0.0
        self._poem_start = None          # when progress was seen at 1
        self._last_progress = None
        self._pending = None             # a poem just finished: judged on the next check
        self._weekend_from_start = False
        self.flags = {"perfect_sayori": 0, "perfect_natsuki": 0, "perfect_yuri": 0, "perfect_monika": 0,
                      "fast_poem": 0, "poetry_slam": 0, "weekend_unbroken": 0}

    def _connect(self):
        """Find the game's Python. On Windows DDLC.exe is a launcher that starts lib/windows-i686/
        DDLC.exe, which loads Python a moment later: until then this is tried again every 2 s."""
        self._next_try = time.monotonic() + 2.0
        if self._own:                      # a handle from a try that failed
            self._own.close()
            self._own = None
        try:
            proc = self._proc
            ps = _pointer_size(proc)
            if ps and ps != proc.pointer_size:
                proc = self._own = memreader.open_process(proc.pid, ps)
            self.rp, target = renpy_live.find_renpy_process(proc, ps or proc.pointer_size)
            if target is not proc:
                self._own = target
            self.ok = self.rp.store() is not None
            self.error = None if self.ok else "the game hasn't finished starting"
        except (renpy_live.NotRenpy, OSError, ValueError) as e:
            self.rp, self.error = None, str(e)

    def close(self):
        if self._own:
            self._own.close()

    def cheats(self) -> list[str]:
        """Ren'Py's console and developer menu, which are off unless the game's files were changed."""
        if not self.rp or not self.ok:
            return []
        out = []
        for what, name in (("console", "console"), ("developer mode", "developer")):
            try:
                if self.rp.config(name) is True:
                    out.append(f"Ren'Py {what}")
            except (OSError, struct.error, ValueError):
                pass                              # in the middle of a change: next time
        return out

    def read(self, name: str):
        now = time.monotonic()
        if self.rp is None and now >= self._next_try:
            self._connect()
        if now - self._at > 0.2:
            self._at = now
            self._update(now)
        return self.values.get(name)

    def _update(self, now: float):
        if not self.rp:
            return
        rp = self.rp
        if rp.store() is None:
            return
        self.ok = True
        get = rp.pvar
        vals = derive(get, lambda labels: rp.seen_labels(labels))
        vals["monika_deleted_at"] = rp.pdict_get("_changed", "monika_kill") if vals["monika_deleted"] else None
        # The poem game
        progress = rp.var("progress")
        if isinstance(progress, int):
            act = vals["act"]
            if progress == 1 and self._last_progress != 1:
                self._poem_start = now
            if self._pending:
                self._judge(self._pending, rp, act)
                self._pending = None
            if progress > POEM_WORDS and isinstance(self._last_progress, int) and self._last_progress <= POEM_WORDS:
                self._pending = {"started": self._poem_start, "ended": now}
            if 1 <= progress <= POEM_WORDS and self._poem_start is not None and act in (0, 1, 2) \
                    and now - self._poem_start >= POEM_LOOP_SECONDS:
                self.flags["poetry_slam"] = 1
            if progress > POEM_WORDS and not self._pending:
                self._poem_start = None
        self._last_progress = progress if isinstance(progress, int) else None
        # Yuri's weekend, from its first lines to the end, in one run of the game
        yk = get("yuri_kill")
        if isinstance(yk, int):
            if 0 < yk <= 10:
                self._weekend_from_start = True
            if yk >= WEEKEND_END and self._weekend_from_start:
                self.flags["weekend_unbroken"] = 1
        vals.update(self.flags)
        self.values = vals

    def _judge(self, poem: dict, rp, act):
        totals = {"sayori": rp.var("sPointTotal"), "natsuki": rp.var("nPointTotal"), "yuri": rp.var("yPointTotal")}
        if act == 3:
            self.flags["perfect_monika"] = 1          # every word is "Monika"
        else:
            bonus_to = rp.var("ch1_choice") if act == 0 and rp.var("chapter") == 1 else None
            for girl, total in totals.items():
                if isinstance(total, (int, float)) and total == PERFECT + (5 if girl == bonus_to else 0):
                    self.flags[f"perfect_{girl}"] = 1
        if poem["started"] is not None and poem["ended"] - poem["started"] < FAST_POEM_SECONDS:
            self.flags["fast_poem"] = 1


def _pointer_size(proc) -> int | None:
    """32 or 64-bit Python, from its module's header (the Windows build is 32-bit, Linux's 64)."""
    for name, base, _size in proc.modules():
        n = name.lower()
        if n in renpy_live.PYTHON_MODULES or n.startswith("libpython2.7"):
            head = proc.read(base, 0x200)
            if head[:4] == b"\x7fELF":
                return 8 if head[4] == 2 else 4
            if head[:2] == b"MZ":
                off = int.from_bytes(head[0x3C:0x40], "little")
                magic = int.from_bytes(proc.read(base + off + 24, 2), "little")
                return 8 if magic == 0x20B else 4
    return None
