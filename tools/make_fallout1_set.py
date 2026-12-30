# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds sets/fallout1.json: Prism Achievers' own Fallout 1 set.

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
    "MASTER_BLOWN": 18, "MASTER_DEAD": 53, "VATS_COUNTDOWN": 147, "COUNTDOWN_TO_DESTRUCTION": 55, "RESCUE_TANDI": 103, "TANDI_DEAD": 27,
    "RADSCORPION_SEED": 43, "GOT_CONFESSION": 42, "CAPTURE_GIZMO": 104,
    "BUST_SKULZ": 555, "SAVE_SINTHIA": 143, "NECROP_WATER_PUMP_FIXED": 31, "NECROP_MUTANTS_KILLED": 29,
    "MISSING_CARAVAN": 106, "BECOME_AN_INITIATE": 108, "FIND_LOST_INITIATE": 109,
    "START_POWER": 139, "FIX_FARM": 138,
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
    # Read in every script and every map of the Steam game, Dec 30 2026. Romero, Julianna and Heather have scripts
    # but aren't placed on any map, nor created by any script, so ROMEO_JULIET and FIND_AGENT can't be finished;
    # and the only creature of the "plant" kind is the Master. In their place,
    # things most players walk past, and the state each town is left in.
    "DOG_EMPATHY": 5,       # 1: Dogmeat is yours (JunkDog.int: fed an iguana, or met in a leather jacket); 0 if he dies
    "NUKA_COLA_ADDICT": 189,    # set by the game itself (item.cc), 1 bottle in 10; back to 0 about a week later
    "HIRED_BY_GIZMO": 39, "KILLIAN_DEAD": 37,
    "MISTAKEN_ID": 116,     # 1: the Khans take you for Garl's dead father (RaidMap.int: a man, Luck 9+, half the time)
    # What the ending slides look at (endgame.cc, endgame_slideshow):
    "NECROPOLIS_INVADED": 13, "NECROP_WATER_CHIP_TAKEN": 30, "SHADY_SANDS_INVADED": 12, "ARADESH_STATUS": 604,
    "TANDI_STATUS": 26, "JUNKTOWN_INVADED": 15, "ENEMY_BROTHERHOOD": 250, "RAIDERS": 69, "TOTAL_RAIDERS": 115,
}
# The Pip-Boy's holodisk list (pipboy.cc), as variables: set once a disk has been read.
HOLODISKS = [162, 163, 161, 164, 165, 166, 167, 209, 210, 211, 212, 234, 235, 258, 259, 260, 237, 311]

# The world map's 12 places and their maps. The game keeps no clean record of having been there: the world map's
# first_visit_flag is also set for places you've only been told about, and each town's first MARK_ variable starts at 1.
# So the app notes each one down as you stand in it.
PLACES = {
    "Vault 13": ["V13ENT", "VAULT13"], "Vault 15": ["VAULTENT", "VAULTBUR"], "Shady Sands": ["SHADYE", "SHADYW"],
    "Junktown": ["JUNKENT", "JUNKKILL", "JUNKCSNO"], "Raiders": ["RAIDERS"],
    "Necropolis": ["HOTEL", "HALLDED", "WATRSHD", "VAULTNEC"], "Hub": ["HUBENT", "HUBDWNTN", "HUBHEIGT", "HUBOLDTN", "HUBWATER"],
    "Brotherhood": ["BROHDENT", "BROHD12", "BROHD34"], "Military base": ["MBENT", "MBSTRG12", "MBVATS12"],
    "Glow": ["GLOWENT", "GLOW1", "GLOW2"], "Boneyard": ["LAADYTUM", "LABLADES", "LAFOLLWR", "LAGUNRUN", "LARIPPER"],
    "Cathedral": ["CHILDRN1", "CHILDRN2", "MSTRLR12", "MSTRLR34"],
}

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


def player(name: str, spec: dict, op: str, n: int, label: str) -> dict:
    return {"field": field(name, spec, label), "op": op, "value": n}


def places_seen(n: int) -> dict:
    field("place", {"place": PLACES}, "the world map place you're in")
    fields["places_seen"] = {"src": "counter", "mode": "distinct", "from": ["place"], "verified": True,
                             "label": "different places visited"}
    return {"field": "places_seen", "op": ">=", "value": n}


# Item numbers (PROTO\\ITEMS).
POWER_ARMOR, HARDENED_POWER_ARMOR, TURBO_PLASMA_RIFLE, RED_RYDER_LE = 3, 232, 233, 162
GUNS_AND_GRENADES = [8, 9, 10, 11, 12, 13, 15, 16, 18, 22, 23, 24, 25, 26, 27, 28, 94, 118, 120, 122, 143, 159, 161, 162,
                     233, 241, 242]      # fists alone do "no damage" to a deathclaw, seen in game: blades and hammers count
FILM_DIPPED = 10                         # DIPEDV.MVE: the Lieutenant or the Master has you dipped
ZAX_WINS = [312, 150]                    # ZAX.MSG 150, "you will need additional practice to defeat me"


def kills(kind: str, n: int) -> dict:
    return {"field": field("kills_" + kind, {"kills": kind}, f"{kind} kills"), "op": ">=", "value": n}


DAY = lambda: field("day", {"time": "day"}, "day of the adventure")
# MASTER_DEAD is never written by any script (checked against every script in MASTER.DAT and the Steam
# patch's DATA\SCRIPTS): MASTER_BLOWN is set to 1 by the Master's own script and by the nuke, so it covers both.
# Both are set the moment the charge is armed, and stay set if you then die in the blast. Each has its own countdown
# (the time it was armed), and only the world map puts that back to 0: you got out and it went off (worldmap.cc).
VATS = {"all": [at_least("VATS_BLOWN", 1), exactly("VATS_COUNTDOWN", 0)]}
MASTER = {"all": [at_least("MASTER_BLOWN", 1), exactly("COUNTDOWN_TO_DESTRUCTION", 0)]}
WIN = {"all": VATS["all"] + MASTER["all"]}


# The story's order: what the game makes you do first (order.py), [] for nothing.
AFTER = {"out_of_the_vault": [], "the_dead_are_friendly": [], "chip_off_the_old_block": ["the_dead_are_friendly"],
         "vats_all_folks": [], "the_unity_is_broken": [], "war_never_changes": ["vats_all_folks", "the_unity_is_broken"]}
# What the app notes every minute while the game runs, and which of these can only grow.
GROWS = ["day", "level", "holodisks", "kills_rat", "kills_super_mutant", "kills_deathclaw", "kills_total", "vats_blown"]
TRAIL = GROWS + ["master_blown", "find_water_chip"]      # master_blown: the bomb can be disarmed again
TRAIL += ["map_" + m for m in (
    "vaultent", "vaultbur", "hallded", "hotel", "watrshd", "vaultnec", "tardis", "foot", "fsauser", "talkcow", "colatruk")]


def A(id, title, tier, desc, cond, emblem, tags=(), type=None, group=None):
    a = {"id": id, "title": title, "tier": tier, "description": desc, "origin": "Prism Achievers original",
         "condition": cond, "needs": sorted(_fields_of(cond)), "tags": list(tags), "emblem": emblem,
         "icon": f"icons/fallout1/{id}.png"}
    if type:
        a["type"] = type
    if id in AFTER:
        a["after"] = AFTER[id]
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
          VATS, "burst", type="progression"),
        A("the_unity_is_broken", "The Unity Is Broken", "diamond", "Defeat the Master.",
          MASTER, "crown", type="progression"),
        A("war_never_changes", "War Never Changes", "diamond", "Destroy both the vats and the Master: the wasteland is safe.",
          WIN, "flag", type="win_condition"),
        A("if_you_cant_beat_them", "If You Can't Beat Them", "silver", "Join the Unity: let them dip you in the vats.",
          player("film_dipped", {"film": FILM_DIPPED}, "==", 1, "the film of you being dipped has played"),
          "drop", ["story", "secret"]),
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
        A("the_house_always_wins", "The House Always Wins", "silver", "Take Gizmo's side: bring him Killian's dog tags.",
          exactly("HIRED_BY_GIZMO", 2),         # Gizmo.int: 1 takes the job, 2 shown the tags, on his way to pay
          "crown", ["side", "choice"], "missable"),
        A("skulz_and_bones", "Skulz and Bones", "silver", "Help Lars bust the Skulz gang.", done("BUST_SKULZ"), "shield", ["side"]),
        A("hostage_negotiator", "Hostage Negotiator", "silver", "Rescue Sinthia in Junktown: talk the raider down or take him out, and keep her alive.",
          {"all": [done("SAVE_SINTHIA"),       # 2 whether she's saved or killed, so also the state of her map (Killian's):
                   {"field": map_var("JUNKKILL", 3), "op": "==", "value": 3},   # the raider talked down or killed
                   {"field": map_var("JUNKKILL", 0), "op": "!=", "value": 2}]},  # Sinthia's death sets 2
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
        A("green_thumb", "Green Thumb", "silver", "Fix the hydroponic farms of the Adytum.",
          exactly("FIX_FARM", 9304), "gear", ["side"]),     # 9302 parts found, 9303 Smitty repairs, 9304 Miles pays
        A("exit_interview", "Exit Interview", "silver",
          "Calm Theresa's rebels in Vault 13, before you hand in the water chip.",
          exactly("CALM_REBELS", 2), "arch", ["side"], "missable"),
        A("gang_busters", "Gang Busters", "gold", "End the Boneyard's gang war: bring down the Regulators with the Blades.",
          exactly("BLADES", 2), "shield", ["side"]),
        A("khan_job", "Khan Job", "silver", "Kill Garl, leader of the Khans.",
          at_least("GARL_DEAD", 1), "crosshair", ["side", "choice"]),
        A("light_reading", "Light Reading", "gold", "Read 12 holodisks: they show up in the Pip-Boy's Archives.",
          {"field": field("holodisks", {"count_nonzero": HOLODISKS}, "holodisks read"), "op": ">=", "value": 12},
          "disk", ["collectible"]),
        # Things most players walk past
        A("mans_best_friend", "Man's Best Friend", "silver", "Make friends with Dogmeat in Junktown.",
          exactly("DOG_EMPATHY", 1), "heart", ["side"]),
        A("under_the_knife", "Under the Knife", "silver", "Pay the Brotherhood's doctor to operate on you.",
          {"all": [on_map("BROHD12"),                             # nothing else raises the sheet's stats during play
                   {"field": field("stats_total", {"stat": "all"}, "the seven stats added up"), "op": "increased"}]},
          "gear", ["side"]),
        A("checkmate", "Checkmate", "silver", "Lose a game of chess to the computer in the Glow.",
          player("zax_wins", {"says": ZAX_WINS}, "==", 1, "ZAX saying you need more practice"),   # it can't be beaten:
          "crown", ["side"]),              # ZAX.INT waits for a critical success, which stat checks never give (stat.cc)
        A("cola_nut", "Cola Nut", "silver", "Drink Nuka-Cola until you can't live without it.",
          exactly("NUKA_COLA_ADDICT", 1), "bottle", ["luck"]),
        A("healthy_glow", "Healthy Glow", "silver", "Soak up 500 rads.",
          {"all": [player("rads", {"player": "rads"}, ">=", 500, "radiation"),
                   player("hp", {"player": "hp"}, ">=", 1, "hit points")]}, "bolt", ["side"]),
        A("skin_of_your_teeth", "By the Skin of Your Teeth", "gold", "Come out of a fight with 5 hit points or fewer.",
          {"all": [{"field": field("fighting", {"combat": "on"}, "in a fight"), "from": 1, "to": 0},
                   player("hp", {"player": "hp"}, "<=", 5, "hit points"),
                   player("hp", {"player": "hp"}, ">=", 1, "hit points")]}, "heart", ["skill"]),
        A("heavy_metal", "Heavy Metal", "gold", "Put on Power Armor.",
          player("power_armor", {"wears": [POWER_ARMOR, HARDENED_POWER_ARMOR]}, "==", 1, "wearing Power Armor"),
          "shield", ["collectible"]),
        A("overkill", "Overkill", "gold", "Carry the Hardened Power Armor and the Turbo Plasma Rifle together.",
          player("overkill_items", {"carries": [HARDENED_POWER_ARMOR, TURBO_PLASMA_RIFLE]}, "==", 2,
                 "Hardened Power Armor and Turbo Plasma Rifle carried"), "crosshair", ["collectible"]),
        A("see_the_world", "See the World", "gold", "Visit all 12 places on the world map.",
          places_seen(12), "steps", ["collectible"]),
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
        A("shoot_your_eye_out", "You'll Shoot Your Eye Out", "gold", "Find the Red Ryder LE BB gun.",
          player("red_ryder", {"carries": [RED_RYDER_LE]}, "==", 1, "Red Ryder LE BB Gun carried"),   # USEDCAR.MAP
          "crosshair", ["secret", "luck", "collectible"]),
        # Grind
        A("wasteland_saint", "Wasteland Saint", "gold", "Earn the reputation of Champion.",
          at_least("CHAMPION_REPUTATION", 1), "star", ["grind"]),
        A("the_chosen_ones_ancestor", "The Chosen One's Ancestor", "gold", "Reach level 21, the highest there is.",
          {"field": field("level", {"pc_stat": "level"}, "level"), "op": ">=", "value": 21}, ["number", "21"], ["grind"]),
        A("pest_control", "Pest Control", "silver", "Kill 50 rats.", kills("rat", 50), ["skull", ""], ["grind"]),
        A("mutant_problem_solved", "Mutant Problem Solved", "gold", "Kill 100 super mutants.",
          kills("super_mutant", 100), ["skull", ""], ["grind"]),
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
        A("fast_fashion", "Fast Fashion", "gold", "Be in Power Armor by day 30.",
          {"all": [{"field": "power_armor", "op": "==", "value": 1}, {"field": day, "op": "<=", "value": 30}]},
          "stopwatch", ["speedrun"], group="challenges"),
        A("claws_down", "Claws Down", "gold", "Kill a deathclaw up close: no guns, no explosives.",
          {"all": [{"field": field("kills_deathclaw", {"kills": "deathclaw"}, "deathclaw kills"), "op": "increased"},
                   player("gun_in_hand", {"holds": GUNS_AND_GRENADES}, "==", 0, "a gun or grenade in either hand")]},
          "crosshair", ["skill"], group="challenges"),
        A("dead_ringer", "Dead Ringer", "gold", "Get taken for Garl's dead father by the Khans.",
          {"all": [on_map("RAIDERS"), exactly("MISTAKEN_ID", 1)]}, ["skull", ""], ["secret", "luck"], group="challenges"),
        A("war_sometimes_changes", "War Sometimes Changes", "diamond", "Save the wasteland with 10 kills or fewer.",
          {"all": [WIN, player("kills_total", {"kills": "total"}, "<=", 10, "everything you've killed")]},
          "flag", ["skill", "playthrough"], group="challenges"),
        A("dumb_luck", "Dumb Luck", "diamond", "Save the wasteland with an Intelligence of 3 or less.",
          {"all": [WIN, player("intelligence", {"stat": "intelligence"}, "<=", 3, "Intelligence on the character sheet")]},
          "star", ["playthrough"], group="challenges"),
        A("the_goodest_boy", "The Goodest Boy", "diamond", "Save the wasteland with Dogmeat still alive.",
          {"all": [WIN, exactly("DOG_EMPATHY", 1)]}, "heart", ["skill", "playthrough"], group="challenges"),
        A("happily_ever_after", "Happily Ever After", "diamond",
          "Save the wasteland with a good ending for Necropolis, Shady Sands, Junktown and the Brotherhood, and the Khans gone for good.",
          {"all": [WIN,
                   exactly("NECROPOLIS_INVADED", 0), at_least("NECROP_WATER_CHIP_TAKEN", 1), exactly("NECROP_WATER_PUMP_FIXED", 2),
                   exactly("SHADY_SANDS_INVADED", 0), exactly("ARADESH_STATUS", 0),
                   {"any": [exactly("TANDI_STATUS", 0), exactly("TANDI_STATUS", 2)]},
                   exactly("JUNKTOWN_INVADED", 0), exactly("CAPTURE_GIZMO", 2), exactly("KILLIAN_DEAD", 0),
                   exactly("ENEMY_BROTHERHOOD", 0), at_least("RAIDERS", 2), exactly("GARL_DEAD", 1),
                   {"field": gv("TOTAL_RAIDERS"), "op": "<", "value": 8}]},
          "star", ["playthrough"], group="challenges"),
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
        "trail": {"_how": "What the app notes every minute while the game runs.", "every_seconds": 60,
                  "fields": TRAIL, "monotone": GROWS},
        "fields": fields,
        "achievements": achs,
    }


if __name__ == "__main__":
    out = HERE / "sets" / "fallout1.json"
    out.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", out)
