# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds sets/xiii.json: XIII - Classic (2003), the original game, which has no achievements.

    python tools/make_xiii_set.py

The set is the 2020 remake's achievements, on the original. Two sources, both read-only:
  * the running game (xiii_live.py), first for everything: kills with what weapon and where they hit,
    knockouts, guards that spotted you, damage taken, what you pick up, the grappling hook, the difficulty,
    deaths, levels finished (and how long they took) and the credits
  * the game's own log (System/XIII.log, unreal_log.py), only as a backup: when the game runs as
    administrator its memory can't be read, and the log still has levels, objectives, deaths and credits
Plus three of our own for what only the original has (its 8 skills, the Plain Rock hostage, a level
without being spotted). Left out: only the remake's gold collectibles, which the original doesn't have.
Documents: the 7 document pickups (DOC_MAPS); the dossier menu itself unlocks by progress.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
REMAKE = "XIII (2020) remake"
OURS = "Prism Achievers original"

f = lambda name, op, value: {"field": name, "op": op, "value": value}      # noqa: E731
# The original's collectible documents (checked against all 35 maps): one XIIIDocuments pickup each in these
# levels, two in Palace01 (carried by two guests). The dossier menu's 12 files unlock by progress, not pickups.
DOC_MAPS = {"amos01": 1, "kello01b": 1, "prock03": 1, "spads02a": 1, "palace01": 2, "bateau01": 1}
DOCS_ALL = sum(DOC_MAPS.values())
# n different documents: per level, the most ever picked up there, so a replay can't count twice.
docs = lambda n: f("documents_distinct", ">=", n)   # noqa: E731
# Either one unlocks it: memory is the instant one; the log is there for when memory can't be read
# (the game run as administrator).
either = lambda name, op, value: {"any": [f(name, op, value), f(f"{name}_log", op, value)]}   # noqa: E731
done = lambda m: either(f"done_{m}", "==", 1)                               # noqa: E731
goal = lambda m, n: f(f"goal_{m}_{n}_log", "==", 1)                         # log only: objectives mid-level
# Timed by the level's own clock from its start (the log only knows the time since the last checkpoint).
quick = lambda m, secs: {"all": [f(f"done_{m}", "==", 1), f(f"secs_{m}", "<", secs)]}      # noqa: E731
credits = either("credits", "==", 1)
credits_on = lambda d: {"all": [credits, f("difficulty", ">=", d)]}         # noqa: E731

on = lambda stat: f(stat, ">=", 1)       # noqa: E731

# (id, title, description, tier, type, condition). Tier from the remake's trophy grade, as every ported
# set does (tiers.py): bronze -> silver, silver -> gold, gold -> diamond.
ACHS = [
    ("that_was_easy", "That was easy!", "Finish the campaign on any difficulty.", "silver", "win_condition",
     credits),
    ("made_it", "Made it!", "Finish the campaign on Normal or harder.", "gold", None, credits_on(1)),
    # Difficulty: 0 Arcade, 1 Normal, 2 Realistic, 3 XXX (the hardest; the menu code sets all four).
    ("authentic_xiii_agent", "Authentic XIII Agent", "Finish the campaign on XXX, the hardest difficulty.", "diamond",
     None, credits_on(3)),
    ("untouchable", "Untouchable", "Finish a level without taking any damage.", "diamond", None, f("untouched_levels", ">=", 1)),
    ("pacifist", "Pacifist", "Finish a level without killing anyone (knocking them out is fine).", "silver", None, f("pacifist_levels", ">=", 1)),
    ("get_good", "Get good", "Die more than 25 times.", "silver", None, either("deaths_total", ">", 25)),
    ("davy_jones_locker", "Davy Jones Locker", "Have XIII drown.", "gold", None, f("drowned", "==", 1)),
    ("stealth_master", "Stealth master", "Eliminate 5 enemies in a row without alerting them.", "gold", None,
     f("unseen_streak_max", ">=", 5)),
    ("headhunter", "Headhunter", "Get 15 headshot kills in one level.", "silver", None, f("headshots_level_max", ">=", 15)),
    ("tough_guy", "Tough guy", "Knock out 5 enemies in a row using only your fists.", "silver", None,
     f("fist_ko_streak_max", ">=", 5)),
    ("join_the_creed", "Join the Creed", "Stab 15 enemies from behind without being noticed.", "gold", None,
     f("unseen_stabs_total", ">=", 15)),
    ("invincible", "Invincible", "Eliminate 10 enemies in a row without taking damage.", "silver", None,
     f("clean_kill_streak_max", ">=", 10)),
    ("medic", "Medic!", "Find 10 medkits.", "silver", None, f("medkits_total", ">=", 10)),
    ("authentic_cowboy", "Authentic cowboy", "Kill 6 enemies with a single revolver magazine.", "gold", None,
     f("cowboy_max", ">=", 6)),
    ("do_you_feel_lucky", "Do you feel lucky?", "Kill an enemy with a headshot using the very last revolver bullet you have: an empty cylinder and no spare ammo.", "silver", None,
     f("last_bullet_kills", ">=", 1)),
    ("sniper_expert", "Sniper expert", "Kill 5 enemies in a row with the sniper rifle.", "silver", None,
     f("sniper_streak_max", ">=", 5)),
    ("boom_all_dead", "Boom! All dead!", "Kill 3 or more enemies with one grenade.", "silver", None,
     f("grenade_multi_max", ">=", 3)),
    ("open_sesame", "Open sesame", "Unlock 15 doors, with a lockpick or their key.", "silver", None, f("doors_total", ">=", 15)),
    ("monster_kill", "Monster kill", "Kill 4 enemies at once with the bazooka.", "gold", None, f("rocket_multi_max", ">=", 4)),
    ("hard_to_kill", "Hard to kill", "Collect 20 pieces of armour.", "silver", None, f("armour_total", ">=", 20)),
    ("i_am_a_tank_now", "I am a tank now", "Get full armour: a helmet and a vest.", "silver", None, f("full_armour", "==", 1)),
    ("friendly_neighbourhood", "Friendly neighbourhood", "Swing from one grappling hook to another 3 times without touching the floor.",
     "silver", None, f("hook_chain_max", ">=", 3)),
    ("bar_fighter", "Bar fighter", "Eliminate 20 enemies with improvised weapons.", "silver", None, f("improvised_total", ">=", 20)),
    ("pass_out", "Pass out", "Reach the truck in Brighton Beach.", "silver", "progression", done("plage01")),
    ("expert_pilot", "Expert Pilot", "Escape the canyons on a jet.", "silver", "progression", done("prock04b")),
    ("get_to_the_choppa", "Get to the choppa", "Complete the Sanctuary cliff section in under 3 minutes.", "silver", None,
     quick("sanc03", 180)),
    ("not_so_secret_now", "Not so secret now", "Find the secret entrance to the Sanctuary.", "silver", "progression",
     {"any": [goal("sanc01", 0), done("sanc01")]}),
    ("infiltration_completed", "Infiltration Completed", "Find a way into Emerald Base.", "silver", "progression",
     {"any": [goal("hual01b", 1), done("hual01b")]}),
    # Documents: the 7 pickups of the original (DOC_MAPS), each counted once.
    ("yet_another_mystery", "Yet Another Mystery", "Find your first document.", "silver", None, docs(1)),
    ("amateur_investigator", "Amateur Investigator", "Find 3 different documents.", "silver", None, docs(3)),
    ("private_eye", "Private eye", "Find 5 different documents.", "silver", None, docs(5)),
    ("i_know_too_much", "I know too much", f"Find all {DOCS_ALL} documents.", "gold", None, docs(DOCS_ALL)),
    ("now_i_understand", "Now I understand", f"Find all {DOCS_ALL} documents and remember all 8 skills.",
     "diamond", None, {"all": [docs(DOCS_ALL), f("skills_learned", ">=", 8)]}),
    ("spring_break", "Spring break", "Destroy everything at the beach house.", "silver", None, f("spring_break", "==", 1)),
    ("sting_like_a_bee", "Sting like a bee", "Destroy the punching bag at FBI headquarters.", "gold", None,
     f("punching_bag", "==", 1)),
    ("finish_him", "Finish him", "Knock the armour off an enemy, then finish him in hand-to-hand.", "gold", None,
     f("finish_him", "==", 1)),
    ("last_word", "Last word", "Empty a full revolver with the alternate fire without missing a shot.", "gold", None,
     f("last_word", "==", 1)),
    # Our own, for what only the 2003 game has.
    ("total_recall", "Total Recall", "Remember all 8 of XIII's skills.", "gold", None, f("skills_learned", ">=", 8), OURS),
    ("hostage_situation", "Hostage Situation", "Use a hostage to get past the Plain Rock checkpoint.", "silver", None,
     {"any": [goal("prock03", 1), done("prock03")]}, OURS),
    ("ghost", "Ghost", "Finish a level without a single guard spotting you.", "gold", None, f("unseen_levels", ">=", 1), OURS),
    # What most people walk past.
    ("off_season", "Off-Season", "Shoot down the gunship that chases you along Brighton Beach.", "gold", None,
     on("helicopter_down"), OURS),
    ("duck_season", "Duck Season", "Bring down a duck at Kellownee Lake.", "silver", None, on("ducks_shot"), OURS),
    ("do_not_feed", "Do Not Feed", "Swim right up to one of the sharks off the SPADS island.", "silver", None,
     on("shark_close"), OURS),
    ("combination_shot", "Combination Shot", "Knock someone out with a billiard ball at the Bristol Suites.", "silver", None,
     on("cue_ball_kos"), OURS),
    ("human_shield", "Human Shield", "Kill an enemy while holding someone hostage.", "silver", None,
     on("hostage_kills"), OURS),
    ("top_shelf", "Top Shelf", "Swing up to the weapons hidden on top of the containers in the submarine pen.", "gold", None,
     on("arms_cache"), OURS),
    ("whatevers_handy", "Whatever's Handy", "Take people down with 5 different kinds of objects: chairs, bottles, brooms, "
     "bricks...", "gold", None, f("improvised_kinds", ">=", 5), OURS),
    ("heads_up", "Heads Up", "Knock someone out by landing on his head.", "silver", None, on("jump_kos"), OURS),
    ("movie_night", "Movie Night", "Turn on the projector at FBI headquarters.", "silver", None, on("fbi_projector"), OURS),
    ("tech_support", "Tech Support", "Use all 4 computers, the telex and the projector at FBI headquarters.", "gold", None,
     f("fbi_gadgets", ">=", 6), OURS),
    ("let_off_some_steam", "Let Off Some Steam", "Daze the Mongoose with the missiles' steam 3 times in one fight.", "gold",
     None, f("mongoose_dazed_max", ">=", 3), OURS),
]

# Challenges (their own set: points, but not part of the Master): XIII's own moments and gadgets.
# "Realistic or XXX" ones need the whole level on that difficulty (dying and reloading doesn't restart a
# level; switching down cancels it).
CHALLENGES = [
    ("iron_will", "Iron Will", "Finish 5 levels in a row on Realistic or XXX without dying once.", "diamond",
     f("clean_level_streak_max", ">=", 5)),
    ("uninvited_guest", "Uninvited Guest",
     "Find where the Clan of Twenty meets under the Sanctuary on Realistic or XXX without anyone spotting you.",
     "diamond", on("uninvited_guest")),
    ("unarmed_and_dangerous", "Unarmed and Dangerous",
     "Escape Plain Rock's high-security block on Realistic or XXX, taking down at least 5 guards with only your fists "
     "and whatever furniture is lying around.", "diamond", on("unarmed_asylum")),
    ("mongoose_hunt", "Five Pills and a Prayer",
     "Beat the Mongoose healing at most 5 times (counted from your last death or load).", "diamond",
     on("mongoose_few_heals")),
    ("keep_your_cool", "Keep Your Cool", "Beat the Mongoose without getting caught in the missiles' steam yourself (counted "
     "from your last death or load).", "gold", on("mongoose_no_steam")),
    ("by_a_thread", "By a Thread", "Finish a level on Realistic or XXX with 5 health or less.", "gold", on("by_a_thread")),
    ("silent_camp", "Beige Tent", "Clear the SPADS around the beige tent on Realistic or XXX without the camp ever "
     "spotting you.", "gold", on("silent_camp")),
    ("tarzan", "Tarzan", "Kill an enemy while hanging from your grappling hook.", "gold", on("hook_kills")),
    ("death_from_above", "Death From Above", "Kill an enemy while sliding down a zip line.", "gold", on("zipline_kills")),
    ("robin_hood", "Robin Hood", "Kill 15 different enemies with crossbow bolts to the head in one playthrough.",
     "gold", f("crossbow_headshots", ">=", 15)),
    ("counter_sniper", "Counter-Sniper", "Kill an enemy sniper with your own sniper rifle.", "gold", on("counter_sniper")),
    ("full_arsenal", "Full Arsenal", "Kill someone with each of the game's 15 weapons, from the throwing knife to the "
     "bazooka.", "diamond", f("guns_used", ">=", 15)),
    ("cold_turkey", "Cold Turkey", "Finish 3 levels in a row on Realistic or XXX without healing, taking down at least "
     "3 enemies in each.", "gold", f("no_heal_streak_max", ">=", 3)),
    ("circus_act", "Circus Act", "Kill an enemy with a throwing knife from 15 metres away.", "gold", f("far_knife", ">=", 15)),
    ("getaway_driver", "Getaway Driver", "Drive away from Brighton Beach within 5 minutes of waking up.", "gold",
     quick("plage01", 300)),
]

# What each asks for (tags.py), and the story steps in order (order.py).
TAGS = {
    "made_it": ["difficulty"], "authentic_xiii_agent": ["difficulty"], "untouchable": ["skill", "no_hit"],
    "pacifist": ["restriction"], "get_good": ["secret"], "davy_jones_locker": ["secret"], "stealth_master": ["skill"],
    "headhunter": ["skill"], "tough_guy": ["restriction"], "join_the_creed": ["skill", "grind"], "invincible": ["no_hit"],
    "medic": ["collectible"], "authentic_cowboy": ["skill"], "do_you_feel_lucky": ["skill"], "sniper_expert": ["skill"],
    "boom_all_dead": ["skill"], "open_sesame": ["grind"], "monster_kill": ["skill"], "hard_to_kill": ["collectible"],
    "i_am_a_tank_now": ["collectible"], "friendly_neighbourhood": ["skill"], "bar_fighter": ["grind"],
    "get_to_the_choppa": ["speedrun"], "yet_another_mystery": ["collectible", "missable"],
    "amateur_investigator": ["collectible", "missable"], "private_eye": ["collectible", "missable"],
    "i_know_too_much": ["collectible", "missable"], "now_i_understand": ["collectible", "missable"],
    "spring_break": ["secret", "missable"], "sting_like_a_bee": ["secret", "missable"], "finish_him": ["skill"],
    "last_word": ["skill"], "total_recall": ["collectible", "missable"], "hostage_situation": ["story"],
    "ghost": ["skill", "restriction"], "off_season": ["skill", "missable"], "duck_season": ["secret", "missable"],
    "do_not_feed": ["secret", "missable"], "combination_shot": ["secret", "missable"], "human_shield": ["skill"],
    "heads_up": ["secret", "skill"], "movie_night": ["secret", "missable"], "tech_support": ["secret", "missable"],
    "let_off_some_steam": ["secret", "skill"], "keep_your_cool": ["skill", "no_hit"],
    "top_shelf": ["secret", "missable"], "whatevers_handy": ["collectible"],
    "iron_will": ["difficulty", "no_hit"], "uninvited_guest": ["difficulty", "restriction"],
    "unarmed_and_dangerous": ["difficulty", "restriction"], "mongoose_hunt": ["skill", "restriction"],
    "by_a_thread": ["difficulty", "luck"], "silent_camp": ["difficulty", "restriction"], "tarzan": ["skill"],
    "death_from_above": ["skill"], "robin_hood": ["skill", "grind"], "counter_sniper": ["skill"],
    "full_arsenal": ["collectible"], "cold_turkey": ["difficulty", "restriction"], "circus_act": ["skill"],
    "getaway_driver": ["speedrun"],
}
AFTER = {"pass_out": [], "expert_pilot": ["pass_out"], "not_so_secret_now": ["pass_out"],
         "infiltration_completed": ["pass_out"],
         "that_was_easy": ["expert_pilot", "not_so_secret_now", "infiltration_completed"]}

# Unlocked by a goal within a level, which only the log records: the level being played has to agree.
WHERE = {"not_so_secret_now": "sanc01", "infiltration_completed": "hual01b", "hostage_situation": "prock03"}

# Engine stats (xiii_live.Engine): per game session; the ones that add up over sessions get a counter.
LIVE = ["difficulty", "deaths", "untouched_levels", "pacifist_levels", "drowned", "unseen_streak_max", "headshots_level_max",
        "fist_ko_streak_max", "clean_kill_streak_max", "cowboy_max", "last_bullet_kills", "sniper_streak_max",
        "grenade_multi_max", "rocket_multi_max", "full_armour", "hook_chain_max", "skills_learned", "finish_him",
        "last_word", "unseen_levels", "spring_break", "punching_bag",
        "clean_level_streak_max", "by_a_thread", "uninvited_guest", "unarmed_asylum", "silent_camp", "hook_kills",
        "zipline_kills", "counter_sniper", "mongoose_few_heals", "crossbow_headshots", "helicopter_down", "ducks_shot",
        "shark_close", "arms_cache", "cue_ball_kos", "hostage_kills", "improvised_kinds", "guns_used", "far_knife",
        "no_heal_streak_max", "jump_kos", "fbi_projector", "fbi_gadgets", "mongoose_dazed_max", "mongoose_no_steam"]
TOTALS = {"unseen_stabs_total": "unseen_stabs", "medkits_total": "medkits_found", "doors_total": "doors_unlocked",
          "armour_total": "armour_found", "improvised_total": "improvised_kos"}


# Not seen unlocking in the running game yet (December 2026: the rest was): the situation takes real play.
UNSEEN = {"grenade_multi_max", "counter_sniper", "far_knife", "by_a_thread", "clean_level_streak_max", "uninvited_guest",
          "unarmed_asylum", "silent_camp", "no_heal_streak_max", "improvised_total", "ducks_shot"}


def _leaves(c):
    if "field" in c:
        yield c
    for k in ("any", "all"):
        for x in c.get(k, []):
            yield from _leaves(x)


def build() -> dict:
    fields: dict = {}
    for stat in LIVE + list(TOTALS.values()):
        fields[stat] = {"src": "memory", "xiii": {"stat": stat}, "type": "u32", "verified": False,
                        "label": f"live: {stat}"}
    for total, stat in TOTALS.items():
        fields[total] = {"src": "counter", "from": stat, "verified": False, "label": f"{stat}, all sessions"}
    fields["deaths_total"] = {"src": "counter", "from": "deaths", "verified": False, "label": "deaths, all sessions"}
    for m in DOC_MAPS:                     # documents per level: the best ever, then added up
        fields[f"docs_{m}"] = {"src": "memory", "xiii": {"stat": f"docs:{m}"}, "type": "u32", "verified": False,
                               "label": f"live: documents picked up in {m}"}
        fields[f"docs_{m}_best"] = {"src": "counter", "from": f"docs_{m}", "mode": "max", "verified": False,
                                    "label": f"most documents ever picked up in {m}"}
    fields["documents_distinct"] = {"src": "sum", "of": [f"docs_{m}_best" for m in DOC_MAPS], "verified": False,
                                    "label": "different documents found"}
    fields["deaths_total_log"] = {"src": "counter", "source": "log", "key": "deaths", "session": "session",
                                  "verified": True, "label": "Player deaths, all sessions (log)"}
    for cond in [a[5] for a in ACHS] + [c[4] for c in CHALLENGES]:
        for c in _leaves(cond):
            name = c["field"]
            if name in fields:
                continue
            log = name.endswith("_log")
            base = name[:-4] if log else name
            if base.startswith(("done_", "secs_")):
                key = base.replace("_", ":", 1)
            elif base.startswith("goal_"):
                key = "goal:{}:{}".format(*base.split("_")[1:])
            else:
                key = base
            if log:
                fields[name] = {"src": "log", "key": key, "verified": base.startswith("done_") or base == "credits",
                                "label": f"{key} (log)"}
            else:
                fields[name] = {"src": "memory", "xiii": {"stat": key}, "type": "u32", "verified": False,
                                "label": f"live: {key}"}
    fields["level"] = {"src": "memory", "xiii": {"stat": "level"}, "type": "u32", "verified": False,
                       "label": "live: the map being played now (confirms what only the log records, like a goal within "
                                "a level)"}
    # What the app notes every minute while the game runs. The ones that never go down say so.
    grows = [*TOTALS, "deaths_total", *(f"docs_{m}_best" for m in DOC_MAPS), "deaths_total_log", "improvised_kinds",
             "guns_used", "credits", *(k for k in fields if k.startswith("done_") and not k.endswith("_log"))]
    trail = {"_how": "What the app notes every minute while the game runs.", "every_seconds": 60,
             "fields": ["level", "difficulty", "deaths", *grows, "documents_distinct"], "monotone": grows}
    for name, fd in fields.items():
        if not name.endswith("_log"):
            fd["verified"] = name not in UNSEEN
    out = []
    for i, t, d, tier, ty, cond, *origin in ACHS:
        a = {"id": i, "title": t, "tier": tier, "description": d, "origin": (origin or [REMAKE])[0], "condition": cond,
             "needs": sorted({c["field"] for c in _leaves(cond)}), "icon": f"icons/xiii/{i}.png",
             "tags": TAGS.get(i, ["story"] if ty else [])}
        if i in AFTER:
            a = {"id": i, "after": AFTER[i], **a}
        if ty:
            a["type"] = ty
        if i in WHERE:
            a["confirm_where"] = {"field": "level", "in": [WHERE[i]]}
        out.append(a)
    for i, t, d, tier, cond in CHALLENGES:
        out.append({"id": i, "title": t, "tier": tier, "description": d, "origin": OURS, "condition": cond,
                    "needs": sorted({c["field"] for c in _leaves(cond)}), "icon": f"icons/xiii/{i}.png",
                    "tags": TAGS[i], "group": "challenges"})
    return {
        "id": "xiii",
        "name": "XIII",
        "site_name": "XIII - Classic (2003)",        # the original, not the 2020 remake
        "set_origin": {"kind": "adapted", "from": "remake"},   # the label on the site (set_origin.py)
        "steam_appid": 1170760,
        "confirm_files": {"hold": 15},
        "trail": trail,
        "process": {"names": ["XIII.exe"], "pointer_size": 4},
        "engine": "xiii",
        "groups": [{"id": "base", "name": "Base game", "kind": "base"},
                   {"id": "challenges", "name": "Challenges", "kind": "challenge"}],
        "notes": ("XIII - Classic, the 2003 original, which never had achievements: the 2020 remake's achievements, "
                  "wherever the original plays the same. Read live from the running game by name (xiii_live.py: Core.dll's "
                  "object list); the game's own log (System/XIII.log, unreal_log.py) is only a backup for when the "
                  "game runs as administrator. Built by "
                  "tools/make_xiii_set.py."),
        "todo": ["Treasure found / Catch them all: the remake's gold collectibles aren't in the original"],
        "save_dirs": {"steam_common": "XIII - Classic/System"},
        "sources": {"log": {"file": "XIII.log", "format": "unreal_log"}},
        "fields": fields,
        "achievements": out,
    }


if __name__ == "__main__":
    game = build()
    path = HERE / "sets" / "xiii.json"
    path.write_text(json.dumps(game, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{path}: {len(game['achievements'])} achievements")
