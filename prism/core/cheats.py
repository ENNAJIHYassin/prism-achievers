# SPDX-License-Identifier: GPL-3.0-or-later
"""A game's own cheats (god mode, a console), and tools that load into the game: what's unlocked once one has
been used is Casual, until the game is started again without it. (Cheat programs running next to a game are
integrity.py's.)

Each engine reader that can see its game's cheats has cheats(), which says what it sees right now:

    XIII      a level with its cheats unlocked, flying
    Oblivion  god mode, and the console commands typed that change the game (looking around is fine)
    DDLC      Ren'Py's console or developer mode switched on

A set can name libraries that only such a tool loads into the game:  "cheats": {"modules": ["TMInterface.dll"]}
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

from prism.core import memreader


class Watch:
    """What one run of a game has shown. A new process starts from nothing; the same one keeps what was seen even
    if the app is started again meanwhile (store: a small file)."""

    def __init__(self, game: dict, store: Path | None = None):
        self.store = store
        self.modules = {m.lower(): m for m in (game.get("cheats") or {}).get("modules", [])}
        self.pid: int | None = None
        self.seen: list[str] = []

    def start(self, pid: int) -> None:
        """A running game, perhaps another one than last time."""
        if pid == self.pid:
            return
        self.pid, self.seen, self._run = pid, [], [pid, memreader.process_started(pid)]
        try:
            before = json.loads(self.store.read_text(encoding="utf-8")) if self.store else {}
            if before.get("run") == self._run and self._run[1] is not None:
                self.seen = [str(c) for c in before["seen"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _save(self) -> None:
        if not self.store:
            return
        try:
            self.store.write_text(json.dumps({"run": self._run, "seen": self.seen}), encoding="utf-8")
        except OSError:
            pass

    def look(self, proc, *readers) -> list[str]:
        """Checks the running game. Returns what wasn't seen before in this run. ProcessGone: it closed."""
        self.start(proc.pid)
        found = []
        for reader in readers:
            if reader is not None:
                try:
                    found += reader.cheats()
                except (OSError, struct.error, ValueError):
                    pass                          # in the middle of loading: next time
        if self.modules:
            try:
                found += [self.modules[n.lower()] for n, _base, _size in proc.modules() if n.lower() in self.modules]
            except OSError:
                pass
        new = [c for c in dict.fromkeys(found) if c not in self.seen]
        if new:
            self.seen += new
            self._save()
        return new

    def look_at(self, pid: int) -> list[str]:
        """The same for a game that's only read through its files (TrackMania): just what it has loaded."""
        if not self.modules:
            return []
        try:
            proc = memreader.open_process(pid, 4)
        except OSError:                           # closing, or running as administrator
            return []
        try:
            return self.look(proc)
        except memreader.ProcessGone:
            return []
        finally:
            proc.close()
