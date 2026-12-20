# SPDX-License-Identifier: GPL-3.0-or-later
"""Achievement types (Steamhunters-style tags): what kind of effort an achievement asks for.

An achievement has any number of these in its set file ("tags": ["side", "missable"]). They are
separate from "type" (progression / win_condition / missable), which decides Beaten; the tags a
type implies are added automatically, so a set never has to repeat them.

The same list is in server/public/site.js (TAGS) and steam_panel.js: keep the three in step.
"""
from __future__ import annotations

# id: (label, what it means). Order = display order.
TAGS: dict[str, tuple[str, str]] = {
    "story":       ("Main story", "Comes with the main story"),
    "side":        ("Side quest", "An optional quest or task"),
    "missable":    ("Missable", "Can be locked out for the rest of the playthrough"),
    "choice":      ("Choice", "Depends on a choice; others exclude it"),
    "collectible": ("Collectible", "Find or collect items or places"),
    "secret":      ("Easter egg", "A secret, a joke or a reference to find"),
    "luck":        ("Luck", "Depends on chance (random encounters, drops)"),
    "build":       ("Build", "Needs a character built a certain way (stats, skills)"),
    "difficulty":  ("Difficulty", "Needs a higher difficulty setting"),
    "skill":       ("Skill", "Hard to execute"),
    "no_hit":      ("No hit", "Without taking damage or without dying"),
    "restriction": ("Restriction", "Play with a self-imposed limit (no kills, no items...)"),
    "speedrun":    ("Speedrun", "Within a time or day limit"),
    "grind":       ("Grind", "Repeat something many times"),
    "playthrough": ("Playthrough", "Needs a separate or extra playthrough"),
}

_FROM_TYPE = {"progression": ["story"], "win_condition": ["story"], "missable": ["missable"]}


def of(a: dict) -> list[str]:
    """The achievement's tags, known ones only, with those its type implies, in display order."""
    got = set(a.get("tags") or []) | set(_FROM_TYPE.get(a.get("type") or "", []))
    return [t for t in TAGS if t in got]


def unknown(a: dict) -> list[str]:
    return [t for t in (a.get("tags") or []) if t not in TAGS]
