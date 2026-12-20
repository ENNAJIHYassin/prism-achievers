# SPDX-License-Identifier: GPL-3.0-or-later
"""Progress on a game, the RetroAchievements way: Played, Beaten or Mastered, per set.

Sets: every achievement belongs to one set ("group"): the base set, a DLC set or a challenge set.
A game's sets are listed in its "groups" (the base set is always there, even when not listed):
    "groups": [{"id": "base", "name": "Base set", "kind": "base"},
               {"id": "dlc_the_pit", "name": "The Pit", "kind": "dlc"},
               {"id": "speedrun", "name": "Speedrun challenges", "kind": "challenge"}]
    an achievement: "group": "dlc_the_pit"        (no "group" means the base set)

Statuses (RetroAchievements' rules):
    Beaten    every "progression" achievement of the base set, plus any one "win_condition" one
              (a game with no win condition is beaten by its progression alone). A set with neither
              type marked can't be beaten, only mastered.
    Mastered  every base-set achievement, the Master included. DLC and challenge sets don't count:
              they have their own progress on the bar.
    Played     played, but neither of those.
An achievement's "type" is "progression", "win_condition" or "missable" (just a warning label).
"""
from __future__ import annotations

KINDS = ("base", "dlc", "challenge")
TYPES = ("progression", "win_condition", "missable")
BASE = "base"


def group_of(ach: dict) -> str:
    return ach.get("group") or BASE


def groups(game: dict) -> list[dict]:
    """The game's sets, base first, each {id, name, kind}."""
    out = [dict(g) for g in game.get("groups") or []]
    if not any(g["id"] == BASE for g in out):
        out.insert(0, {"id": BASE, "name": "Base set", "kind": "base"})
    for g in out:
        g.setdefault("kind", "base" if g["id"] == BASE else "dlc")
        g.setdefault("name", g["id"])
    return sorted(out, key=lambda g: KINDS.index(g["kind"]) if g["kind"] in KINDS else 9)


def counted(game: dict) -> list[dict]:
    """The achievements that count for progress (developer test ones don't)."""
    return [a for a in game.get("achievements", []) if not str(a.get("id", "")).startswith("test_")]


def status(game: dict, unlocks: dict) -> dict:
    """Progress with Verified and Casual play (modes.py): the bar ("steps", "groups") fills with every
    unlock; "status" and its dates count Verified unlocks only; "casual_status" is "beaten" or
    "mastered" when Casual unlocks would make it so (shown as a hollow badge), else None."""
    every = _judge(game, unlocks)
    verified = _judge(game, {k: v for k, v in unlocks.items() if not (isinstance(v, dict) and v.get("casual"))})
    rank = {"played": 0, "beaten": 1, "mastered": 2}
    return {**every, "status": verified["status"], "beaten_at": verified["beaten_at"],
            "mastered_at": verified["mastered_at"],
            "casual_status": every["status"] if rank[every["status"]] > rank[verified["status"]] else None}


def _judge(game: dict, unlocks: dict) -> dict:
    """unlocks: {achievement id: {"unlocked_at": iso, ...}} (or any mapping of unlocked ids).
    Returns {"status", "beaten_at", "mastered_at", "can_beat", "steps", "groups": [{id, name, kind, got, total}]}.
    steps: {"played": bool, "beat": {got, total} or None (no story marked), "master": {got, total}}: the
    story achievements count towards Beaten, the rest of the base set towards Mastered."""
    achs = counted(game)
    got = lambda a: a["id"] in unlocks
    when = lambda a: (unlocks.get(a["id"]) or {}).get("unlocked_at") if isinstance(unlocks, dict) else None
    base = [a for a in achs if group_of(a) == BASE]
    prog = [a for a in base if a.get("type") == "progression"]
    wins = [a for a in base if a.get("type") == "win_condition"]
    can_beat = bool(prog or wins)

    beaten_at = None
    if can_beat and all(got(a) for a in prog) and (not wins or any(got(a) for a in wins)):
        # The moment it was beaten: the last progression unlock, or the first win if that came later.
        times = [when(a) for a in prog if when(a)]
        first_win = min((when(a) for a in wins if got(a) and when(a)), default=None)
        beaten_at = max(times + ([first_win] if first_win else []), default=None)
        beaten = True
    else:
        beaten = False
    mastered = bool(base) and all(got(a) for a in base)
    mastered_at = max((when(a) for a in base if when(a)), default=None) if mastered else None

    # The three steps of the progress bar: played, then the story (to Beaten), then the rest (to Mastered).
    beat_total = len(prog) + (1 if wins else 0)
    beat_got = sum(1 for a in prog if got(a)) + (1 if any(got(a) for a in wins) else 0)
    base_got = sum(1 for a in base if got(a))
    steps = {
        "played": any(got(a) for a in achs),
        "beat": {"got": beat_got, "total": beat_total} if can_beat else None,
        "master": {"got": max(0, base_got - beat_got), "total": max(0, len(base) - beat_total)},
    }

    sets = []
    for g in groups(game):
        members = [a for a in achs if group_of(a) == g["id"]]
        if members:
            sets.append({**g, "got": sum(1 for a in members if got(a)), "total": len(members)})
    return {
        "status": "mastered" if mastered else "beaten" if beaten else "played",
        "beaten_at": beaten_at if beaten else None,
        "mastered_at": mastered_at,
        "can_beat": can_beat,
        "steps": steps,
        "groups": sets,
    }
