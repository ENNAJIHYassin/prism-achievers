# SPDX-License-Identifier: GPL-3.0-or-later
"""The order achievements must be unlocked in: a set's rule.

Each achievement can list what has to be unlocked before it:
    "after": ["exodus"]          (achievement ids from the same set)

Every story achievement ("type": "progression" or "win_condition", in any set of the game) must say
so, even when nothing comes before it ("after": []): it's a decision made on purpose, never forgotten.
Only orders the game itself forces belong here (Undertale's areas follow one another; Fallout's water
chip is in Necropolis), never the usual route: a speedrunner who skips Vault 15 played fair.

Steps of the same count follow each other on their own: "1 item, 2 items, 3 items", "kill 50 rats"
after "kill your first rat". Any achievement whose rule is one "field >= number" (or ">") gets the
smaller steps of that same field, in the same set, as its prerequisites.

An unlock that comes before one of its prerequisites is Casual.
"""
from __future__ import annotations

STORY = ("progression", "win_condition")


def _group(a: dict) -> str:
    return a.get("group") or "base"


def _counted(game: dict) -> list[dict]:
    return [a for a in game.get("achievements", []) if not str(a.get("id", "")).startswith("test_")]


def _step(cond) -> tuple[str, float] | None:
    """(field, threshold) for a rule that is a single "field >= n" or "field > n"."""
    if not isinstance(cond, dict) or set(cond) - {"field", "op", "value"}:
        return None
    if cond.get("op") not in (">=", ">") or not isinstance(cond.get("value"), (int, float)) or isinstance(cond.get("value"), bool):
        return None
    return cond["field"], cond["value"] + (0.5 if cond["op"] == ">" else 0)


def prerequisites(game: dict) -> dict[str, list[str]]:
    """{achievement id: [ids that must be unlocked first]}: what the set declares, plus count steps."""
    achs = _counted(game)
    out: dict[str, list[str]] = {}
    steps: dict[tuple[str, str], list[tuple[float, str]]] = {}
    for a in achs:
        s = _step(a.get("condition"))
        if s:
            steps.setdefault((_group(a), s[0]), []).append((s[1], a["id"]))
    for a in achs:
        if (a.get("condition") or {}).get("all_achievements"):
            continue                                   # a Master: it already needs everything
        after = a.get("after")                         # problems() reports what isn't a list of ids
        need = [p for p in after if isinstance(p, str)] if isinstance(after, list) else []
        s = _step(a.get("condition"))
        if s:
            smaller = [i for v, i in steps.get((_group(a), s[0]), []) if v < s[1]]
            need += [i for i in smaller if i not in need]
        if need:
            out[a["id"]] = need
    return out


def problems(game: dict) -> list[str]:
    """What's wrong with a set's order rules (empty when fine)."""
    achs = _counted(game)
    ids = {a["id"] for a in achs}
    out = []
    for a in achs:
        after = a.get("after")
        if a.get("type") in STORY and after is None:
            out.append(f"{a['id']}: a story achievement must say what comes before it (\"after\": [...], or [] for nothing)")
        if after is not None and not (isinstance(after, list) and all(isinstance(p, str) for p in after)):
            out.append(f"{a['id']}: \"after\" must be a list of achievement ids")
            continue
        for p in after or []:
            if p not in ids:
                out.append(f"{a['id']}: \"after\" names an unknown achievement: {p}")
            elif p == a["id"]:
                out.append(f"{a['id']}: can't come after itself")
    # No loops: A after B after A could never be unlocked in order.
    need = prerequisites(game)
    state: dict[str, int] = {}

    def visit(i: str, path: list[str]) -> None:
        if state.get(i) == 2:
            return
        if state.get(i) == 1:
            out.append("order loop: " + " -> ".join(path + [i]))
            return
        state[i] = 1
        for p in need.get(i, []):
            if p in ids:
                visit(p, path + [i])
        state[i] = 2

    for i in sorted(ids):
        visit(i, [])
    return out


def missing(ach_id: str, need: dict[str, list[str]], unlocks: dict) -> list[str]:
    """The prerequisites of an achievement that aren't unlocked yet (Casual ones count: they're done)."""
    return [p for p in need.get(ach_id, []) if p not in unlocks]
