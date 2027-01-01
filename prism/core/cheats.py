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

import struct

from prism.core import memreader


class Watch:
    """What one run of a game has shown. A new process starts from nothing."""

    def __init__(self, game: dict):
        self.modules = {m.lower(): m for m in (game.get("cheats") or {}).get("modules", [])}
        self.pid: int | None = None
        self.seen: list[str] = []

    def look(self, proc, *readers) -> list[str]:
        """Checks the running game. Returns what wasn't seen before in this run. ProcessGone: it closed."""
        if proc.pid != self.pid:
            self.pid, self.seen = proc.pid, []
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
        self.seen += new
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
