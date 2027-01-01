# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds sets/trackmania.json: Prism Achievers' own set for TrackMania Nations Forever (free on Steam).

The game has no achievements anywhere (no Steam list, no console version), so this set is made from
scratch. Everything is read from the replays the game writes itself at the finish line (trackmania.py,
tm_gbx.py): times against the medal times in the game's own track files, respawns, the inputs (gas,
brake, steering) and the car's path (air time, top speed). Only valid replays driven by a profile on
the player's PC count.

Medal times, air time and top speed were checked against the 65 author replays that ship with the
game, and against real runs on the developer's PC (A01, A02).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from prism.readers import trackmania  # noqa: E402

OURS = "Prism Achievers"
TRACK = {t["code"]: t for t in trackmania.CAMPAIGN}


def f(name, op, value):
    return {"field": name, "op": op, "value": value}


def n(kind=None, group=None):
    return sum(1 for t in trackmania.CAMPAIGN if (kind is None or t["kind"] == kind) and (group is None or t["group"] == group))


def clock(ms):
    m, s = divmod(ms / 1000, 60)
    h, m = divmod(int(m), 60)
    return f"{h}:{m:02d}:{s:05.2f}" if h else f"{m}:{s:05.2f}"


ALL = len(trackmania.CAMPAIGN)
E05, D14, A12 = TRACK["E05"], TRACK["D14"], TRACK["A12"]

# (id, title, description, tier, type, tags, condition)
BASE = [
    ("green_flag", "Green Flag", "Finish A01.", "silver", "", [], f("a01_finished", "==", 1)),
    ("white_out", "White Out", "Finish all 15 White tracks.", "silver", "progression", [],
     f("finished_white", ">=", n(group="white"))),
    ("going_green", "Going Green", "Finish all 15 Green tracks.", "silver", "progression", [],
     f("finished_green", ">=", n(group="green"))),
    ("feeling_blue", "Feeling Blue", "Finish all 15 Blue tracks.", "gold", "progression", [],
     f("finished_blue", ">=", n(group="blue"))),
    ("seeing_red", "Seeing Red", "Finish all 15 Red tracks.", "gold", "progression", [],
     f("finished_red", ">=", n(group="red"))),
    ("back_in_black", "Back in Black", "Finish all 5 Black tracks, E05's 60 laps included.", "diamond", "win_condition",
     [], f("finished_black", ">=", n(group="black"))),
    ("bronze_age", "Bronze Age", f"Get a bronze medal or better on all {ALL} tracks.", "gold", "", ["grind"],
     f("bronze_all", ">=", ALL)),
    ("silver_lining", "Silver Lining", f"Get a silver medal or better on all {ALL} tracks.", "diamond", "", ["grind", "skill"],
     f("silver_all", ">=", ALL)),
    ("white_gold", "White Gold", "Get a gold medal on every White track.", "silver", "", ["skill"],
     f("gold_white", ">=", n(group="white"))),
    ("emerald_city", "Emerald City", "Get a gold medal on every Green track.", "gold", "", ["skill"],
     f("gold_green", ">=", n(group="green"))),
    ("blue_ribbon", "Blue Ribbon", "Get a gold medal on every Blue track.", "gold", "", ["skill"],
     f("gold_blue", ">=", n(group="blue"))),
    ("red_carpet", "Red Carpet", "Get a gold medal on every Red track.", "diamond", "", ["skill"],
     f("gold_red", ">=", n(group="red"))),
    ("black_gold", "Black Gold", f"Get a gold medal on every Black track, E05 under {clock(E05['gold'])} included.",
     "diamond", "", ["skill"], f("gold_black", ">=", n(group="black"))),
    ("signed_by_the_author", "Signed by the Author", "Beat the author time on any track.", "silver", "", ["skill"],
     f("author_all", ">=", 1)),
    ("ghostwriter", "Ghostwriter", "Beat the author time on 10 tracks.", "gold", "", ["skill"], f("author_all", ">=", 10)),
    ("bestseller", "Bestseller", "Beat the author time on 30 tracks.", "diamond", "", ["skill"], f("author_all", ">=", 30)),
    ("air_time", "Air Time", f"Get a gold medal on all {n(kind='acrobatic')} Acrobatic tracks.", "gold", "", ["skill"],
     f("gold_acrobatic", ">=", n(kind="acrobatic"))),
    ("parkour", "Parkour", f"Get a gold medal on all {n(kind='obstacle')} Obstacle tracks.", "gold", "", ["skill"],
     f("gold_obstacle", ">=", n(kind="obstacle"))),
    ("ludicrous_speed", "Ludicrous Speed", f"Beat the author time on all {n(kind='speed')} Speed tracks.", "diamond", "",
     ["skill"], f("author_speed", ">=", n(kind="speed"))),
    ("blink", "Blink and You'll Miss It", "Finish A04 in under 6.00 seconds.", "gold", "", ["skill"],
     f("a04_best", "<", 6000)),
    ("no_second_chances", "No Second Chances", "Finish D15's 10 laps without respawning.", "gold", "", ["no_hit"],
     f("d15_clean", "==", 1)),
    ("marathon", "Marathon", "Finish E05: 60 laps, over an hour of driving.", "diamond", "", [], f("e05_finished", "==", 1)),
    ("hang_time", "Hang Time", "Stay in the air for 3 seconds in one jump.", "silver", "", [], f("longest_air", ">=", 3.0)),
    ("frequent_flyer", "Frequent Flyer", "Stay in the air for 4.5 seconds in one jump.", "gold", "", ["skill"],
     f("longest_air", ">=", 4.5)),
    ("airline_miles", "Airline Miles", "Spend 30 seconds in the air in a single run (jumps of a second or more).", "gold",
     "", [], f("air_total", ">=", 30.0)),
    ("five_hundred_club", "Five Hundred Club", "Reach 500 km/h.", "gold", "", ["skill"], f("top_kmh", ">=", 500.0)),
]

CHALLENGES = [
    ("so_close", "So Close", "Finish a track no more than 0.10 s slower than its author time.", "silver", ["skill"],
     f("so_close", ">=", 1)),
    ("purist", "Purist", "Get a gold medal on every White track, each run without respawning.", "gold", ["no_hit", "skill"],
     f("purist_white", ">=", n(group="white"))),
    ("white_lightning", "White Lightning", "Beat the author time on every White track.", "gold", ["skill"],
     f("author_white", ">=", n(group="white"))),
    ("pedal_to_the_metal", "Pedal to the Metal", "Finish D12 without ever letting go of the accelerator.", "gold",
     ["restriction"], f("d12_full_gas", "==", 1)),
    ("not_an_ambiturner", "Not an Ambiturner",
     f"Finish A12 without steering left, with a gold medal ({A12['gold'] / 1000:.2f} or better).", "gold",
     ["restriction", "skill"], f("a12_noleft_gold", "==", 1)),
    ("iron_lungs", "Iron Lungs", f"Finish all {n(kind='endurance')} Endurance tracks without respawning.", "diamond",
     ["no_hit"], f("clean_endurance", ">=", n(kind="endurance"))),
    ("brakes_are_optional", "Brakes Are Optional",
     f"Finish D14 without touching the brake, in gold time or better ({clock(D14['gold'])}).", "diamond",
     ["restriction", "skill"], f("d14_nobrake_gold", "==", 1)),
    ("sixty_laps_no_mistakes", "Sixty Laps, No Mistakes", "Finish E05 without respawning.", "diamond", ["no_hit"],
     f("e05_clean", "==", 1)),
    ("under_the_hour", "Under the Hour", f"Finish E05 in under 1:00:00 (its author time is {clock(E05['author'])}).",
     "diamond", ["speedrun", "skill"], f("e05_best", "<", 3600000)),
    ("six_hundred_club", "Six Hundred Club", "Reach 600 km/h.", "diamond", ["skill"], f("top_kmh", ">=", 600.0)),
    ("clean_sheet", "Clean Sheet", f"Finish all {ALL} tracks without respawning.", "diamond", ["no_hit", "grind"],
     f("clean_all", ">=", ALL)),
    ("faster_than_nadeo", "Faster than Nadeo", f"Beat the author time on all {ALL} tracks.", "diamond", ["skill", "grind"],
     f("author_all", ">=", ALL)),
]

LABELS = {
    "a01_finished": "A01 finished", "a04_best": "A04 best time (ms)", "d15_clean": "D15 finished without respawning",
    "e05_finished": "E05 finished", "e05_best": "E05 best time (ms)", "e05_clean": "E05 finished without respawning",
    "longest_air": "Longest single jump (s)", "air_total": "Most air in one run (s, jumps of 1 s+)",
    "top_kmh": "Top speed (km/h)", "so_close": "Tracks within 0.10 s of the author time",
    "purist_white": "White tracks with a gold, respawn-free run", "d12_full_gas": "D12 finished on full gas",
    "a12_noleft_gold": "A12 gold without steering left", "d14_nobrake_gold": "D14 gold without braking",
    "clean_endurance": "Endurance tracks finished without respawning", "clean_all": "Tracks finished without respawning",
}


def build() -> dict:
    keys = set()
    out = []
    for i, t, d, tier, ty, tg, cond in BASE:
        a = {"id": i, "title": t, "tier": tier, "description": d, "origin": OURS, "condition": cond,
             "needs": [cond["field"]], "icon": f"icons/trackmania/{i}.png", "tags": tg}
        if ty:
            a["type"] = ty
        out.append(a)
        keys.add(cond["field"])
    for i, t, d, tier, tg, cond in CHALLENGES:
        out.append({"id": i, "title": t, "tier": tier, "description": d, "origin": OURS, "condition": cond,
                    "needs": [cond["field"]], "icon": f"icons/trackmania/{i}.png", "tags": tg, "group": "challenges"})
        keys.add(cond["field"])
    fields = {k: {"src": "replays", "key": k, "verified": True,
                  "label": LABELS.get(k, k.replace("_", " "))} for k in sorted(keys)}
    return {
        "id": "trackmania",
        "name": "TrackMania Nations Forever",
        "site_name": "TrackMania Nations Forever (2008)",
        "set_origin": {"kind": "original"},   # the label on the site (set_origin.py)
        "steam_appid": 11020,
        "process": {"names": ["TmForever.exe"], "pointer_size": 4},
        # The library TMInterface puts inside the game: it drives from a script, rewinds and slows time down.
        "cheats": {"modules": ["TMInterface.dll"]},
        "groups": [{"id": "base", "name": "Base game", "kind": "base"},
                   {"id": "challenges", "name": "Challenges", "kind": "challenge"}],
        "notes": ("Prism Achievers' own set for TrackMania Nations Forever's 65-track solo campaign, which never had "
                  "achievements. Read from the replays the game writes at the finish line (trackmania.py, tm_gbx.py): "
                  "only valid replays driven by a profile on the player's PC count. Medal times come from the game's own "
                  "track files (trackmania_campaign.json). Built by tools/make_trackmania_set.py."),
        "guide_notes": ["The game keeps only your best run on each track: for a respawn-free, no-brake, full-gas or "
                        "no-left run that isn't also your fastest, press 'Save replay' on the results screen.",
                        "Windows may ask to install DirectPlay the first time the game starts: that's a Windows feature "
                        "old games use, safe to install.",
                        "No online account is needed: an offline profile works."],
        "save_dirs": {"windows": ["%DOCUMENTS%/TrackMania"],
                      "proton_relative": "pfx/drive_c/users/steamuser/Documents/TrackMania"},
        "sources": {"replays": {"file": ".", "format": "trackmania"}},
        "fields": fields,
        "achievements": out,
    }


if __name__ == "__main__":
    game = build()
    path = HERE / "sets" / "trackmania.json"
    path.write_text(json.dumps(game, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pts = {"silver": 5, "gold": 15, "diamond": 45}
    base = sum(pts[a["tier"]] for a in game["achievements"] if "group" not in a) + 100
    ch = sum(pts[a["tier"]] for a in game["achievements"] if a.get("group") == "challenges")
    print(f"{path}: {len(game['achievements'])} achievements (+ Master), base {base} pts, challenges {ch} pts")
