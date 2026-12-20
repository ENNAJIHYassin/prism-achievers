# SPDX-License-Identifier: GPL-3.0-or-later
"""Verified and Casual play (like RetroAchievements' Hardcore and Softcore).

Verified is the default. An unlock becomes Casual when:
  - the player chose Casual for that game (tray menu: "Casual mode"), e.g. for a modded playthrough; or
  - it was flagged as not Verified (Cheat Engine, a cheat mod, an edited game file, the console,
    or Steam saying the game wasn't played). The website tells the app which ones, with each heartbeat.
Casual unlocks still pop up, fill the progress bar and show on the profile with a "Casual" mark, but
they don't count for rarity, rankings, or a Verified Beaten / Mastered.

A Casual unlock can be earned again as Verified: play Verified, and once the app has seen the
achievement's condition not met and then met again (a real replay, not an old save), it unlocks again.

Files in the data folder:
    app_settings.json    "casual_games": ["oblivion", ...]   (the player's choice, set from the tray)
    <game>.casual.json   ["ruins", ...]                       (what the website made Casual)
"""
from __future__ import annotations

import json
from pathlib import Path

_cache: dict[Path, tuple[float, object]] = {}


def _read(path: Path, default):
    """JSON from a file, re-read only when it changes (the tracker asks twice a second)."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return default
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    _cache[path] = (mtime, value)
    return value


def casual_games(data_dir: Path) -> set[str]:
    return set((_read(data_dir / "app_settings.json", {}) or {}).get("casual_games") or [])


def is_casual(data_dir: Path, game_id: str) -> bool:
    return game_id in casual_games(data_dir)


def server_casual(data_dir: Path, game_id: str) -> set[str]:
    return set(_read(data_dir / f"{game_id}.casual.json", []) or [])


def save_server_casual(data_dir: Path, game_id: str, ids) -> None:
    ids = sorted(set(ids))
    p = data_dir / f"{game_id}.casual.json"
    if sorted(_read(p, [])) == ids and p.exists():
        return
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(ids), encoding="utf-8")
    tmp.replace(p)
