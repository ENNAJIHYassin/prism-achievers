# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds sets/fallout1.json: Prism Achievers' own Fallout 1 set (docs/fallout1_set_draft.md).

Every achievement reads the running game through fallout1_live.py (no mods, nothing installed):
game variables (numbers from the game's data\\vault13.gam, read from your own MASTER.DAT by
tools/fallout1_probe.py; quests count as done at 2+, the Pip-Boy's own rule), the day, the
difficulty, the current map (special encounters are their own maps), level and kill counters.

    python tools/make_fallout1_set.py        # writes sets/fallout1.json
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent

# Game variables used (index in vault13.gam: name).
G = {
    "BURIED_VAULT": 70, "NECROPOLIS_VISITED": 19, "FIND_WATER_CHIP": 101, "VATS_BLOWN": 17,
    "MASTER_BLOWN": 18, "MASTER_DEAD": 53, "RESCUE_TANDI": 103, "TANDI_DEAD": 27,
    "RADSCORPION_SEED": 43, "GOT_CONFESSION": 42, "CAPTURE_GIZMO": 104,
    "BUST_SKULZ": 555, "SAVE_SINTHIA": 143, "NECROP_WATER_PUMP_FIXED": 31, "NECROP_MUTANTS_KILLED": 29,
    "MISSING_CARAVAN": 106, "BECOME_AN_INITIATE": 108, "FIND_LOST_INITIATE": 109,
    "START_POWER": 139, "ROMEO_JULIET": 127, "FIND_AGENT": 133, "FIX_FARM": 138,
    "CHAMPION_REPUTATION": 157,
    # Checked against every script (MASTER.DAT and the Steam patch's DATA\SCRIPTS), Dec 2026. CURE_JARVIS,
    # KILL_DEATHCLAW, BECOME_BLADE, LOST_BROTHER, GANG_WAR (only ever 1) and KIND_TO_HAROLD are never set by
    # the game, so these stand in for them:
    "DEATHCLAW_SEED": 44,   # 1: set only by DethClaw.int ("deathclaw from the Hub") when it dies
    "GUN_RUNNER": 614,      # Boneyard stages: 9202 = Gabriel: "Let your friends know that they got their weapons"
    "BLADES": 613,          # 9101 Razor's job, 9103/9104 the Blades invade; 2 = LAAdytum: the Regulators are down
    "WATER_THIEF": 188,     # 2: the thief dealt with (500 XP); 3: closed unsolved when the chip is handed in
    "CALM_REBELS": 238,     # 2: Theresa's rebels calmed (or Theresa dead); 3: closed when the chip is handed in
    "GARL_DEAD": 114,       # 1: set only by Garl.int
}
# The Pip-Boy's holodisk list (pipboy.cc), as variables: set once a disk has been read.
HOLODISKS = [162, 163, 161, 164, 165, 166, 167, 209, 210, 211, 212, 234, 235, 258, 259, 260, 237, 311]

fields: dict = {}


def field(name: str, spec: dict, label: str, verified: bool = True) -> str:
    fields[name] = {"src": "memory", "fallout1": spec, "type": "i32", "verified": verified, "label": label}
    return name


def gv(name: str, verified: bool = True) -> str:
    return field(name.lower(), {"gvar": G[name]}, f"{name} (game variable {G[name]})", verified)


def exactly(name: str, n: int, verified: bool = True) -> dict:
    """The success value only: some quests use another value for failing (the Pip-Boy strikes both out)."""
    return {"field": gv(name, verified), "op": "==", "value": n}


def done(name: str, verified: bool = True) -> dict:            # a quest of the Pip-Boy list, done
    return {"field": gv(name, verified), "op": ">=", "value": 2}


def at_least(name: str, n: int, verified: bool = True) -> dict:
    return {"field": gv(name, verified), "op": ">=", "value": n}


def map_var(m: str, i: int) -> str:
    return field(f"mapvar_{m.lower()}_{i}", {"map_var": [m + ".MAP", i]}, f"{m}.MAP variable {i} (only while there)")


def on_map(m: str) -> dict:
    return {"field": field("map_" + m.lower(), {"map": m + ".MAP"}, f"on {m}.MAP"), "op": "==", "value": 1}


def kills(kind: str, n: int) -> dict:
    return {"field": field("kills_" + kind, {"kills": kind}, f"{kind} kills"), "op": ">=", "value": n}


DAY = lambda: field("day", {"time": "day"}, "day of the adventure")
# MASTER_DEAD is never written by any script (checked against every script in MASTER.DAT and the Steam
# patch's DATA\SCRIPTS): MASTER_BLOWN is set to 1 by the Master's own script and by the nuke, so it covers both.
WIN = {"all": [{"field": "vats_blown", "op": ">=", "value": 1}, {"field": "master_blown", "op": ">=", "value": 1}]}


def A(id, title, tier, desc, cond, emblem, tags=(), type=None, group=None):
    a = {"id": id, "title": title, "tier": tier, "description": desc, "origin": "Prism Achievers original",
         "condition": cond, "needs": sorted(_fields_of(cond)), "tags": list(tags), "emblem": emblem,
         "icon": f"icons/fallout1/{id}.png"}
    if type:
        a["type"] = type
    if group:
        a["group"] = group
    return a


def _fields_of(c) -> set:
    if isinstance(c, dict):
        out = {c["field"]} if "field" in c else set()
        for k in ("all", "any"):
            for x in c.get(k, []):
                out |= _fields_of(x)
        return out
    return set()


def build() -> dict:
    gv("VATS_BLOWN"), gv("MASTER_BLOWN")
    day = DAY()
    achs = [
        # Story
        A("rous", "Rodents of Unusual Size", "silver", "Kill your first rat in the caves outside Vault 13.",
          kills("rat", 1), ["skull", ""], ["story"]),
        A("out_of_the_vault", "Out of the Vault", "silver", "Reach Vault 15, the first stop on the hunt for a water chip.",
          {"any": [on_map("VAULTENT"), on_map("VAULTBUR")]}, "arch", type="progression"),   # BURIED_VAULT never passes 1
        A("the_dead_are_friendly", "The Dead Are Friendly", "silver", "Reach Necropolis.",
          {"any": [on_map(m) for m in ("HALLDED", "HOTEL", "WATRSHD", "VAULTNEC")]}, "arch",
          type="progression"),                                         # NECROPOLIS_VISITED is never written
        A("chip_off_the_old_block", "Chip Off the Old Block", "gold", "Bring the water chip home to Vault 13.",
          {"field": gv("FIND_WATER_CHIP"), "op": "==", "value": 2}, "chip", type="progression"),
        A("vats_all_folks", "Vat's All, Folks", "diamond", "Destroy the vats of the Mariposa military base.",
          {"field": "vats_blown", "op": ">=", "value": 1}, "burst", type="progression"),
        A("the_unity_is_broken", "The Unity Is Broken", "diamond", "Defeat the Master.",
          WIN["all"][1], "crown", type="progression"),
        A("war_never_changes", "War Never Changes", "diamond", "Destroy both the vats and the Master: the wasteland is safe.",
          WIN, "flag", type="win_condition"),
        # Towns and people
        A("damsel_not_distressed", "Damsel? Not Distressed", "gold", "Rescue Tandi from the Raiders.",
          done("RESCUE_TANDI"), "chain", ["side"], "missable"),           # TANDI_DEAD is never written
        A("scorpion_king", "Scorpion King", "silver", "Stop the radscorpions of Shady Sands.",
          done("RADSCORPION_SEED"), ["skull", ""], ["side"]),
        A("liquid_assets", "Liquid Assets", "silver",
          "Stop the thief stealing Vault 13's water, before you hand in the water chip.",
          exactly("WATER_THIEF", 2), "drop", ["side"], "missable"),
        A("caught_on_tape", "Caught on Tape", "gold", "Record Gizmo's confession for Killian.",
          at_least("GOT_CONFESSION", 1), "antenna", ["side"], "missable"),
        A("law_and_order", "Law and Order", "silver", "Stop Gizmo.", done("CAPTURE_GIZMO"), "shield", ["side", "choice"]),
        A("skulz_and_bones", "Skulz and Bones", "silver", "Help Lars bust the Skulz gang.", done("BUST_SKULZ"), "shield", ["side"]),
        A("hostage_negotiator", "Hostage Negotiator", "silver", "Rescue Sinthia in Junktown: talk the raider down or take him out, and keep her alive.",
          {"all": [done("SAVE_SINTHIA"),       # 2 whether she's saved or killed, so also the map's own state:
                   {"field": map_var("JUNKENT", 3), "op": "==", "value": 3},   # the raider talked down or killed
                   {"field": map_var("JUNKENT", 0), "op": "!=", "value": 2}]},  # Sinthia's death sets 2
          "chain", ["side"], "missable"),
        A("running_water", "Running Water", "silver", "Fix the Necropolis water pump for the ghouls.",
          done("NECROP_WATER_PUMP_FIXED"), "drop", ["side"]),
        A("watershed_moment", "Watershed Moment", "gold", "Clear the super mutants out of the Watershed.",
          done("NECROP_MUTANTS_KILLED"), "burst", ["side"]),
        A("where_the_caravans_go", "Where the Caravans Go", "gold", "Find out what happens to the Hub's missing caravans.",
          done("MISSING_CARAVAN"), "steps", ["side"]),
        A("clawsome", "Clawsome", "gold", "Kill the Hub's deathclaw.", at_least("DEATHCLAW_SEED", 1), "crosshair", ["side"]),
        A("steel_yourself", "Steel Yourself", "gold", "Become a Brotherhood of Steel initiate.",
          exactly("BECOME_AN_INITIATE", 2), "shield", ["side"]),     # 5: Maxson / Rhombus / Mathia, not joining
        A("leave_no_brother_behind", "Leave No Brother Behind", "silver", "Rescue the Brotherhood's lost initiate from the Hub.",
          exactly("FIND_LOST_INITIATE", 2), "chain", ["side"]),      # 5: set when he dies (his destroy_p_proc)
        A("let_there_be_light", "Let There Be Light", "gold", "Turn the power back on in the Glow.",
          done("START_POWER"), "bolt", ["side"]),
        A("blade_runner", "Blade Runner", "silver", "Get the Gun Runners to arm the Blades of the Boneyard.",
          exactly("GUN_RUNNER", 9202), "steps", ["side"]),
        A("wherefore_art_thou", "Wherefore Art Thou", "silver", "Deliver Romero's locket and help the Boneyard's young lovers.",
          done("ROMEO_JULIET"), "heart", ["side"]),
        A("green_thumb", "Green Thumb", "silver", "Fix the hydroponic farms of the Adytum.",
          exactly("FIX_FARM", 9304), "gear", ["side"]),     # 9302 parts found, 9303 Smitty repairs, 9304 Miles pays
        A("exit_interview", "Exit Interview", "silver",
          "Calm Theresa's rebels in Vault 13, before you hand in the water chip.",
          exactly("CALM_REBELS", 2), "arch", ["side"], "missable"),
        A("spy_hard", "Spy Hard", "silver", "Find the Children of the Cathedral's spy among the Followers.",
          done("FIND_AGENT"), "crosshair", ["side"]),
        A("gang_busters", "Gang Busters", "gold", "End the Boneyard's gang war: bring down the Regulators with the Blades.",
          exactly("BLADES", 2), "shield", ["side"]),
        A("khan_job", "Khan Job", "silver", "Kill Garl, leader of the Khans.",
          at_least("GARL_DEAD", 1), "crosshair", ["side", "choice"]),
        A("light_reading", "Light Reading", "gold", "Read 12 holodisks: they show up in the Pip-Boy's Archives.",
          {"field": field("holodisks", {"count_nonzero": HOLODISKS}, "holodisks read"), "op": ">=", "value": 12},
          "disk", ["collectible"]),
        # Easter eggs: the special encounters
        A("bigger_on_the_inside", "Bigger on the Inside", "gold", "Find the blue police box in the wasteland.",
          on_map("TARDIS"), "policebox", ["secret", "luck"]),
        A("king_of_the_monsters", "King of the Monsters", "gold", "Find the giant footprint, and the poor soul under it.",
          on_map("FOOT"), "footprint", ["secret", "luck"]),
        A("return_to_area_51", "Return to Area 51", "gold", "Find the crashed flying saucer (don't miss the velvet painting of Elvis).",
          on_map("FSAUSER"), "saucer", ["secret", "luck"]),
        A("moo_i_say", "Moo, I Say", "gold", "Meet the herd of brahmin with opinions.",
          on_map("TALKCOW"), ["number", "MOO"], ["secret", "luck"]),
        A("nuka_break", "Nuka Break", "gold", "Find the overturned Nuka-Cola truck.",
          on_map("COLATRUK"), "bottle", ["secret", "luck"]),
        # Grind
        A("wasteland_saint", "Wasteland Saint", "gold", "Earn the reputation of Champion.",
          at_least("CHAMPION_REPUTATION", 1, verified=False), "star", ["grind"]),
        A("the_chosen_ones_ancestor", "The Chosen One's Ancestor", "gold", "Reach level 21, the highest there is.",
          {"field": field("level", {"pc_stat": "level"}, "level"), "op": ">=", "value": 21}, ["number", "21"], ["grind"]),
        A("pest_control", "Pest Control", "silver", "Kill 50 rats.", kills("rat", 50), ["skull", ""], ["grind"]),
        A("mutant_problem_solved", "Mutant Problem Solved", "gold", "Kill 100 super mutants.",
          kills("super_mutant", 100), ["skull", ""], ["grind"]),
        A("claws_down", "Claws Down", "gold", "Kill 5 deathclaws.", kills("deathclaw", 5), "crosshair", ["grind"]),
        A("plant_based_diet", "Plant-Based Diet", "silver", "Kill 10 spore plants.", kills("plant", 10), ["skull", ""], ["grind"]),
        # Challenges set
        A("fresh_water_delivery", "Fresh Water Delivery", "gold", "Bring the water chip home before day 100.",
          {"all": [{"field": "find_water_chip", "op": "==", "value": 2}, {"field": day, "op": "<", "value": 100}]},
          "stopwatch", ["speedrun"], group="challenges"),
        A("before_the_army_marches", "Before the Army Marches", "diamond",
          "Save the wasteland before day 90, when the mutant army takes its first town.",
          {"all": [WIN, {"field": day, "op": "<", "value": 90}]}, "stopwatch", ["speedrun", "skill"], group="challenges"),
        A("hard_times", "Hard Times", "diamond", "Save the wasteland with game and combat difficulty both on Hard.",
          {"all": [WIN, {"field": field("game_difficulty", {"difficulty": "game"}, "game difficulty (0-2)"), "op": "==", "value": 2},
                   {"field": field("combat_difficulty", {"difficulty": "combat"}, "combat difficulty (0-2)"), "op": "==", "value": 2}]},
          "shield", ["difficulty", "playthrough"], group="challenges"),
    ]
    return {
        "id": "fallout1",
        "name": "Fallout",
        "site_name": "Fallout (1997)",          # the original, not Fallout 3 or 4
        "set_origin": {"kind": "original"},   # the label on the site (set_origin.py)
        "steam_appid": 38400,
        "process": {"names": ["falloutwHR.exe", "FALLOUTW.EXE", "falloutw.exe"], "pointer_size": 4},
        "engine": "fallout1",
        "notes": "Prism Achievers' own set for Fallout (1997), which never had achievements. Read live from the "
                 "running game (fallout1_live.py: the game's own variables, at the addresses Fallout 1 Community "
                 "Edition documents). Built by tools/make_fallout1_set.py.",
        "groups": [{"id": "base", "name": "Base game", "kind": "base"},
                   {"id": "challenges", "name": "Challenges", "kind": "challenge"}],
        "fields": fields,
        "achievements": achs,
    }


if __name__ == "__main__":
    out = HERE / "sets" / "fallout1.json"
    out.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", out)
