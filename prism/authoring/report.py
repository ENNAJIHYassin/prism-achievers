# SPDX-License-Identifier: GPL-3.0-or-later
"""What happened in a test session of a set: every value as it changed, and every achievement with the values
that unlocked it. The set maker (make_set.py) writes one per session, so someone without the game can see that
the rules did what they should.

A report names the set, the game's program and its fingerprint, and the values the set reads. It holds no
folder names and nothing about the PC beyond its system (windows, linux).
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from prism.authoring import setfile
from prism.core import tracker

CHANGES_KEPT = 400          # of each value; its lowest, highest and last are always known
SAVE_EVERY = 30.0           # seconds: a crash loses little


def _plain(v):
    return round(v, 4) if isinstance(v, float) else v if isinstance(v, (int, str, bool)) or v is None else str(v)


class Recorder:
    """Give one to tracker.run_tracker(observer=...), then call finish()."""

    def __init__(self, game: dict, set_path: Path, folder: Path, now=time.monotonic):
        self.game, self._now = game, now
        self.start = now()
        when = datetime.now(timezone.utc)
        self.path = folder / f"{game['id']}-{when:%Y%m%d-%H%M%S}.json"
        self.data = {
            "report": 1, "set": game["id"], "set_sha256": hashlib.sha256(Path(set_path).read_bytes()).hexdigest(),
            "started": when.isoformat(timespec="seconds"), "system": tracker.current_os(), "seconds": 0,
            "program": None, "values": {}, "unlocks": [],
        }
        self._last: dict = {}
        self._saved_at = self.start

    def _values(self, st) -> dict:
        out = {}
        for n in self.game["fields"]:
            try:
                out[n] = _plain(st.get(n))
            except (KeyError, TypeError, ValueError):
                out[n] = None
        return out

    def __call__(self, st, got: list[dict], unlocks: dict) -> None:
        t = round(self._now() - self.start, 1)
        for n, v in self._values(st).items():
            seen = self.data["values"].setdefault(n, {"seen": False, "changes": []})
            if v is None or v == self._last.get(n):
                continue
            self._last[n] = v
            seen["seen"], seen["last"] = True, v
            if isinstance(v, (int, float)):
                seen["low"] = min(v, seen.get("low", v))
                seen["high"] = max(v, seen.get("high", v))
            if len(seen["changes"]) < CHANGES_KEPT:
                seen["changes"].append([t, v])
            else:
                seen["more"] = seen.get("more", 0) + 1
        for a in got:
            u = unlocks.get(a["id"], {})
            proof = tracker.proof_of(a, st, self.game)
            self.data["unlocks"].append({
                "id": a["id"], "title": a["title"], "at": t, "rule": setfile.explain(a["condition"]),
                "rule_hash": setfile.rule_hash(a, self.game),
                "live": not u.get("imported"), "in_order": not u.get("out_of_order"),
                "values": {k: _plain(v) for k, v in proof["now"].items()},
                "before": {k: _plain(v) for k, v in proof["prev"].items()}})
        self.data["seconds"] = t
        if got or self._now() - self._saved_at > SAVE_EVERY:
            self.save()

    def set_program(self, path: str | None) -> None:
        """The game's .exe: its name, and its SHA-256 so everyone knows which version was tested."""
        try:
            data = Path(path).read_bytes()
        except (OSError, TypeError):
            return
        self.data["program"] = {"name": Path(path).name, "sha256": hashlib.sha256(data).hexdigest()}

    def save(self) -> None:
        self._saved_at = self._now()
        if not self.data["values"]:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def finish(self) -> Path | None:
        """Saves the report. None if the game was never seen (nothing worth keeping)."""
        if not any(v["seen"] for v in self.data["values"].values()):
            self.path.unlink(missing_ok=True)
            return None
        self.save()
        return self.path


def load_all(folder: Path, set_id: str) -> list[tuple[Path, dict]]:
    out = []
    for p in sorted(folder.glob(f"{set_id}-*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("set") == set_id:
            out.append((p, d))
    return out


def tested(game: dict, reports: list[dict]) -> dict[str, bool]:
    """{achievement id: did it unlock live in a test, with the rule it has now?}. Masters aren't counted."""
    ok = {(u.get("id"), u.get("rule_hash")) for r in reports for u in r.get("unlocks") or [] if u.get("live")}
    return {a["id"]: (a["id"], setfile.rule_hash(a, game)) in ok for a in game["achievements"]
            if not (a.get("condition") or {}).get("all_achievements")}
