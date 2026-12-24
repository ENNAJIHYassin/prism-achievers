# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds sets/oblivion.json from Oblivion's own data file, so every quest stage and faction in the
set is checked against the game. Run when the list changes:

    python tools/make_oblivion_set.py "<Oblivion>/Data/Oblivion.esm"

(Knights.esp is read from the same Data folder.)

The list is the 60 achievements the original game had on Xbox 360 and that Oblivion Remastered has on
Steam: 50 for the base game, 10 for Shivering Isles. The PC version never got them. Knights of the
Nine never had any anywhere, so its 10 are our own, in the same style (one per Relic of the Crusader,
the pilgrimage, joining the order and Umaril). Rules follow UESP's
"Oblivion:Achievements" requirements; guild ranks are read from the player's faction ranks, the main
quest and the two Shivering Isles rituals from quest stages. All of it comes from the save file.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from prism.readers import oblivion_esm  # noqa: E402

# (id, title, description, tier, type, rule) -- rule: ("stage", quest EDID, stage) or ("rank", faction EDID, rank)
MAIN = [
    ("escaped_sewers", "Escaped the Imperial Sewers", "Escaped the Imperial Sewers, Main Quest Beginning.", "silver", "progression", ("stage", "MQ01", 88)),
    ("closed_gate", "Closed an Oblivion Gate", "Closed an Oblivion Gate, Main Quest.", "gold", "progression", ("stage", "MS48", 50)),
    ("shrine_of_dagon", "Located the Shrine of Dagon", "Located the Shrine of Dagon, Main Quest.", "gold", "progression", ("stage", "MQ05", 100)),
    ("daedric_artifact", "Delivered Daedric Artifact", "Delivered Daedric Artifact, Main Quest.", "gold", "progression", ("stage", "MQ08", 30)),
    ("great_gate", "Destroyed the Great Gate", "Destroyed the Great Gate, Main Quest.", "diamond", "progression", ("stage", "MQ14", 50)),
    ("champion_of_cyrodiil", "Champion of Cyrodiil", "Completed the Main Questline.", "diamond", "win_condition", ("stage", "MQ16", 100)),
]


def guild(prefix, faction, joined, ranks, last_desc):
    """Rank achievements for one guild: the first is joining, the last completes its questline."""
    out = []
    for n, rank in enumerate(ranks):
        if n == 0:
            desc, tier = joined, "silver"
        elif n == len(ranks) - 1:
            desc, tier = last_desc, "diamond"
        else:
            desc, tier = f"Reached {rank} rank in the {GUILD_NAMES[faction]}.", "silver" if n < len(ranks) // 2 else "gold"
        rid = f"{prefix}_{rank.lower().replace(' ', '_').replace('-', '_')}"
        out.append((rid, f"{rank}, {GUILD_NAMES[faction]}", desc, tier, None, ("rank", faction, RANK_OF[faction][rank])))
    return out


GUILD_NAMES = {"FightersGuild": "Fighters Guild", "MagesGuild": "Mages Guild", "ThievesGuild": "Thieves Guild",
               "DarkBrotherhood": "Dark Brotherhood", "ArenaCombatants": "Arena"}
RANK_OF: dict = {}   # filled from the data file: faction -> rank name -> number


# Knights of the Nine (Knights.esp): (id, title, description, tier, type, rule)
KOTN = [
    ("kotn_pilgrim", "Pilgrim, Knights of the Nine", "Prayed at all nine Wayshrines of the Divines.", "silver", "progression", ("stage", "NDPilgrim", 20)),
    # The game makes you a Knight Errant at Pelinal's vision (ND01 stage 5), before the Helm or the Priory.
    ("kotn_knight_errant", "Knight Errant, Knights of the Nine", "Received Pelinal's vision after the pilgrimage and became a Knight Errant.", "silver", "progression", ("rank", "NDKnightsoftheNine", 0)),
    ("kotn_helm", "Helm of the Crusader", "Recovered the Helm of the Crusader from Pelinal's shrine.", "silver", "progression", ("stage", "ND01", 50)),
    ("kotn_cuirass", "Cuirass of the Crusader", "Recovered the Cuirass of the Crusader from the Priory's ghostly guardians.", "silver", "progression", ("stage", "ND02", 60)),
    ("kotn_boots", "Boots of the Crusader", "Passed Kynareth's test in the Grove of Trials.", "silver", "progression", ("stage", "ND03", 100)),
    ("kotn_mace", "Mace of the Crusader", "Walked the Path of the Righteous and recovered the Mace.", "gold", "progression", ("stage", "ND04", 100)),
    ("kotn_shield", "Shield of the Crusader", "Recovered the Shield of the Crusader from Fort Bulwark.", "silver", "progression", ("stage", "ND05", 100)),
    ("kotn_gauntlets", "Gauntlets of the Crusader", "Took Kellen's curse upon yourself and claimed the Gauntlets.", "gold", "progression", ("stage", "ND06", 100)),
    ("kotn_sword", "Sword of the Crusader", "Reconsecrated the Sword and held all eight Relics of the Crusader.", "gold", "progression", ("stage", "ND08", 80)),
    ("kotn_umaril", "Divine Crusader, Knights of the Nine", "Destroyed Umaril the Unfeathered.", "diamond", "win_condition", ("stage", "ND10", 100)),
]
KOTN_PROBE_QUEST = "NDPilgrim"     # finds Knights.esp's load-order slot in the running game


def build(esm: Path, knights: Path | None = None) -> dict:
    quests, factions = oblivion_esm.read(esm, 0)
    knights = knights or esm.with_name("Knights.esp")
    # Knights.esp's own forms go under the key "Knights.esp" (slot 0xFE here only to tell them apart).
    kq, kf = oblivion_esm.read(knights, 0xFE)
    pq = kq[KOTN_PROBE_QUEST]
    probe = {"quest": f"{pq.form_id & 0xFFFFFF:06X}", "stages": sorted(pq.stages)}
    plugin_of = lambda fid: "Knights.esp" if fid >> 24 == 0xFE else "Oblivion.esm"   # noqa: E731
    for edid in GUILD_NAMES:
        RANK_OF[edid] = {name.strip().lower(): n for n, name in factions[edid].ranks.items()}
    lower = lambda f: {k: v for k, v in RANK_OF[f].items()}  # noqa: E731
    for f in RANK_OF:
        RANK_OF[f] = {**lower(f), **{k.title(): v for k, v in lower(f).items()}}
    RANK_OF["ThievesGuild"]["Cat Burglar"] = RANK_OF["ThievesGuild"]["cat burglar"]

    achs = []
    achs += [dict(id=i, title=t, description=d, tier=tier, type=ty, rule=r) for i, t, d, tier, ty, r in MAIN]
    rows = []
    rows += guild("arena", "ArenaCombatants", "Joined the Arena in the Imperial City.",
                  ["Pit Dog", "Brawler", "Bloodletter", "Myrmidon", "Warrior", "Gladiator", "Hero", "Champion", "Grand Champion"],
                  "Completed the Arena Questline.")
    rows += guild("db", "DarkBrotherhood", "Join the Dark Brotherhood.",
                  ["Murderer", "Slayer", "Eliminator", "Assassin", "Silencer", "Speaker", "Listener"],
                  "Completed the Dark Brotherhood Questline.")
    rows += guild("fg", "FightersGuild", "Joined the Fighters Guild.",
                  ["Associate", "Apprentice", "Journeyman", "Swordsman", "Protector", "Defender", "Warder", "Guardian", "Champion", "Master"],
                  "Completed the Fighters Guild Questline.")
    rows += guild("mg", "MagesGuild", "Joined the Mages Guild.",
                  ["Associate", "Apprentice", "Journeyman", "Evoker", "Conjurer", "Magician", "Warlock", "Wizard", "Master-Wizard", "Arch-Mage"],
                  "Completed the Mages Guild Questline.")
    rows += guild("tg", "ThievesGuild", "Joined the Thieves Guild.",
                  ["Pickpocket", "Footpad", "Bandit", "Prowler", "Cat Burglar", "Shadowfoot", "Master Thief", "Gray Fox"],
                  "Completed the Thieves Guild Questline.")
    # The Arena's last two use the Xbox names: Champion is a rank, Grand Champion completes it.
    for i, t, d, tier, ty, r in rows:
        if i == "arena_champion":
            tier = "gold"
        if i == "tg_gray_fox":
            t = "Guildmaster, Thieves Guild"
        if i == "fg_master":
            t = "Master, Fighters Guild"
        achs.append(dict(id=i, title=t, description=d, tier=tier, type=ty, rule=r))

    si = [
        ("si_tourist", "Tourist, Shivering Isles", "Reached Tourist rank in the Court of Madness.", "silver", "progression", ("rank", "SECourtofMadnessFaction", 0)),
        ("si_aspirant", "Aspirant, Shivering Isles", "Reached Aspirant rank in the Court of Madness.", "silver", "progression", ("rank", "SECourtofMadnessFaction", 1)),
        ("si_citizen", "Citizen, Shivering Isles", "Reached Citizen rank in the Court of Madness.", "silver", "progression", ("rank", "SECourtofMadnessFaction", 2)),
        # The PC game never gives rank 3 (Madman): finishing Understanding Madness jumps straight to rank 4,
        # which the Cold Flame of Agnon gives again. So these two follow the quests the Xbox ones used
        # (UESP), not the ranks; by rank both would unlock together, one quest early.
        ("si_madman", "Madman, Shivering Isles", "Joined the courts of both Dukes of Madness (Understanding Madness).", "gold", "progression", ("stage", "SE04Shell", 200)),
        ("si_honored_madman", "Honored Madman, Shivering Isles", "Lit the Great Torch with the Flame of Agnon.", "gold", "progression", ("stage", "SE06", 200)),
        # Dementia or Mania: one per playthrough, so the other is missable.
        ("si_duke_dementia", "Duke of Dementia, Shivering Isles", "Became the Duke or Duchess of Dementia.", "gold", "missable", ("stage", "SE07A", 200)),
        ("si_duke_mania", "Duke of Mania, Shivering Isles", "Became the Duke or Duchess of Mania.", "gold", "missable", ("stage", "SE07B", 200)),
        ("si_regent", "Regent, Shivering Isles", "Reached Regent rank in the Court of Madness.", "gold", "progression", ("rank", "SECourtofMadnessFaction", 7)),
        ("si_defender", "Defender, Shivering Isles", "Reached Defender of the Realm rank in the Court of Madness.", "gold", "progression", ("rank", "SECourtofMadnessFaction", 8)),
        ("si_madgod", "Madgod, Shivering Isles", "Completed the Shivering Isles questline.", "diamond", "win_condition", ("rank", "SECourtofMadnessFaction", 9)),
    ]
    achs += [dict(id=i, title=t, description=d, tier=tier, type=ty, rule=r, group="si") for i, t, d, tier, ty, r in si]
    achs += [dict(id=i, title=t, description=d, tier=tier, type=ty, rule=r, group="kotn") for i, t, d, tier, ty, r in KOTN]

    fields, out = {}, []
    for a in achs:
        kind, edid, n = a.pop("rule")
        dlc = a.get("group") == "kotn"
        qs, fs = (kq, kf) if dlc else (quests, factions)
        # Each rule is read live from the running game (oblivion_live.py) and, as a fallback for other
        # builds or the app starting late, from the newest save: either one unlocks it.
        if kind == "stage":
            q = qs[edid]
            assert n in q.stages, f"{edid} has no stage {n}"
            form = f"{plugin_of(q.form_id)}:{q.form_id & 0xFFFFFF:06X}"
            live, key = {"quest": form, "stage": n}, f"stage:{form}:{n}"
            label = f"{q.name} ({edid}) stage {n} done"
            op, value = "==", 1
        else:
            f = fs[edid]
            assert n in f.ranks, f"{edid} has no rank {n}"
            form = f"{plugin_of(f.form_id)}:{f.form_id & 0xFFFFFF:06X}"
            live, key = {"faction": form}, f"rank:{form}"
            label = f"{f.name} rank ({edid}); {n} = {f.ranks[n].strip()}"
            op, value = ">=", n
        if not form.startswith("Oblivion.esm"):
            live["probe"] = probe
        verified = kind == "rank" or edid in ("MQ01", "NDPilgrim")
        fields[a["id"]] = {"src": "memory", "oblivion": live, "type": "u8", "verified": verified, "label": label}
        fields[a["id"] + "_save"] = {"src": "save", "key": key, "verified": verified, "label": label + " (save)"}
        cond = {"any": [{"field": a["id"], "op": op, "value": value},
                        {"field": a["id"] + "_save", "op": op, "value": value}]}
        entry = {"id": a["id"], "title": a["title"], "tier": a["tier"], "description": a["description"],
                 "origin": "Prism Achievers" if dlc else "Xbox 360 / Oblivion Remastered", "condition": cond, "needs": [a["id"]],
                 "icon": f"icons/oblivion/{a['id']}.png"}
        if a.get("type"):
            entry["type"] = a["type"]
        # Achievement types (tags.py): guilds and the Arena are side quests; the two Dukes are a choice.
        entry["tags"] = ["story", "choice"] if a["id"] in ("si_duke_dementia", "si_duke_mania") \
            else [] if a.get("type") else ["side"]
        if a.get("group"):
            entry["group"] = a["group"]
        out.append(entry)
    return {
        "id": "oblivion",
        "name": "The Elder Scrolls IV: Oblivion",
        "site_name": "The Elder Scrolls IV: Oblivion GOTY (2009)",   # not the 2025 Remastered
        "set_origin": {"kind": "ported", "platform": "Xbox 360"},   # the label on the site (set_origin.py)
        "steam_appid": 22330,
        "process": {"names": ["Oblivion.exe"], "pointer_size": 4},
        "engine": "oblivion",
        "notes": ("The 60 achievements of the Xbox 360 version and Oblivion Remastered (50 base game, 10 Shivering "
                  "Isles), which the PC version never had, plus 10 of our own for Knights of the Nine. Read live "
                  "from the running game (oblivion_live.py: quest "
                  "stages and the player's faction ranks, at the addresses xOBSE documents), with the newest save "
                  "file as a fallback (oblivion_save.py). Built by tools/make_oblivion_set.py from Oblivion.esm and Knights.esp."),
        "groups": [{"id": "base", "name": "Base game", "kind": "base"},
                   {"id": "si", "name": "Shivering Isles", "kind": "dlc"},
                   {"id": "kotn", "name": "Knights of the Nine", "kind": "dlc",
                    "origin": {"kind": "original"}}],
        "save_dirs": {"windows": ["%DOCUMENTS%/My Games/Oblivion/Saves"],
                      "linux": [], "proton_relative": "pfx/drive_c/users/steamuser/Documents/My Games/Oblivion/Saves"},
        "sources": {"save": {"file": "*.ess", "format": "oblivion_save"}},
        "fields": fields,
        "achievements": out,
        "integrity": json.loads((HERE / "tools" / "data" / "integrity_oblivion.json").read_text(encoding="utf-8"))["integrity"],
    }


if __name__ == "__main__":
    game = build(Path(sys.argv[1]))
    path = HERE / "sets" / "oblivion.json"
    path.write_text(json.dumps(game, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{path}: {len(game['achievements'])} achievements")
