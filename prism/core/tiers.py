# SPDX-License-Identifier: GPL-3.0-or-later
"""Tiers, points and rarity, in one place.

Tiers: Silver 5, Gold 15, Diamond 45, Master 100 points. Points come only from the tier, so every
game is scored the same way. An achievement's tier is its "tier" field. Sets imported without one take it
from the trophy grade (bronze -> Silver, silver -> Gold, gold -> Diamond, platinum -> Master) or from the
source set's points (up to 5 -> Silver, up to 10 -> Gold, more -> Diamond). Unlocking everything is always Master.

Rarity (% of players who have it), with the cutoffs PSNProfiles shows for PlayStation trophies:
Ultra Rare under 5%, Very Rare under 10%, Rare under 20%, Uncommon under 50%, Common from 50%.
Rarity sits on top of any tier: the Prismatic glow, stronger the rarer the unlock (none for Common).
"""
TIERS = ("silver", "gold", "diamond", "master")
NAMES = {"silver": "Silver", "gold": "Gold", "diamond": "Diamond", "master": "MASTER"}
POINTS = {"silver": 5, "gold": 15, "diamond": 45, "master": 100}
FROM_GRADE = {"bronze": "silver", "silver": "gold", "gold": "diamond", "platinum": "master"}

# (below this %, key, label, Prismatic strength 0..1), rarest first
RARITY = (
    (5.0, "ultra_rare", "ULTRA RARE", 1.0),
    (10.0, "very_rare", "VERY RARE", 0.7),
    (20.0, "rare", "RARE", 0.45),
    (50.0, "uncommon", "UNCOMMON", 0.2),
    (101.0, "common", "COMMON", 0.0),
)
RARE_SOUND_FROM = ("ultra_rare", "very_rare")   # these also get the sparkly *_rare sound


def tier_for(ach: dict) -> str:
    if (ach.get("condition") or {}).get("all_achievements"):
        return "master"
    if ach.get("tier") in POINTS:
        return ach["tier"]
    grade = (ach.get("grade") or "").lower()
    if grade in FROM_GRADE:
        return FROM_GRADE[grade]
    pts = ach.get("points", 0)
    return "silver" if pts <= 5 else "gold" if pts <= 10 else "diamond"


def points_for(ach: dict) -> int:
    if str(ach.get("id", "")).startswith("test_"):
        return 0                       # dev-only achievements are worth nothing
    return POINTS[tier_for(ach)]


def rarity_of(pct) -> tuple[str, str, float] | None:
    """(key, label, glow strength) for a % of players, or None when there's no data yet."""
    if not isinstance(pct, (int, float)) or isinstance(pct, bool) or pct < 0:
        return None
    for below, key, label, strength in RARITY:
        if pct < below:
            return key, label, strength
    return None
