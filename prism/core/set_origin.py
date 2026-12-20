# SPDX-License-Identifier: GPL-3.0-or-later
"""Where a set comes from: the label on the website (site.js: originLabel).

    {"kind": "original"}                            -> Original Prism Achievers
    {"kind": "ported", "platform": "Xbox 360"}      -> Ported from Xbox 360
    {"kind": "adapted", "from": "remake"}           -> Adapted from the Steam remake
"""
from __future__ import annotations

PLATFORMS = ("PS3", "PS4", "PS5", "Xbox 360", "Xbox One", "Xbox Series")
ADAPTED_FROM = ("remake", "remaster")


def problem(origin) -> str | None:
    """None if `origin` is a valid set_origin, otherwise what's wrong with it."""
    if not isinstance(origin, dict):
        return "no set_origin"
    kind = origin.get("kind")
    if kind == "original":
        return None
    if kind == "ported":
        return None if origin.get("platform") in PLATFORMS else f"platform must be one of {', '.join(PLATFORMS)}"
    if kind == "adapted":
        return None if origin.get("from") in ADAPTED_FROM else "from must be remake or remaster"
    return "kind must be original, ported or adapted"


def label(origin) -> str:
    if problem(origin):
        return ""
    if origin["kind"] == "original":
        return "Original Prism Achievers"
    if origin["kind"] == "ported":
        return f"Ported from {origin['platform']}"
    return f"Adapted from the Steam {origin['from']}"
