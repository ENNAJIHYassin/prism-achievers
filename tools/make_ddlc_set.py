# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds sets/ddlc.json: Doki Doki Literature Club (the free 2017 original), adapted from the 19
Steam achievements of Doki Doki Literature Club Plus! (2021).

    python tools/make_ddlc_set.py

12 Plus achievements exist in the original as they are. The other 7 need Plus-only features (the
in-game desktop, the side stories, the picture gallery, Plus's "Exit DDLC" prompt) and are replaced by
7 of our own, from moments of the original. Every rule was checked against DDLC's own script
(scripts.rpa, decompiled) and tried on the real game (ddlc_live.py explains the variables). Values are
read live from the running game (ddlc_live.Engine via renpy_live.py) and, for everything the game keeps,
from its persistent file too (ddlc_live.flat), so progress made before the app was installed counts.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from prism.readers import ddlc_live  # noqa: E402

PLUS = "DDLC Plus (Steam)"
OURS = "Prism Achievers"

# Values the game keeps in its persistent file: read live and from the file.
KEPT = ["act", "scenes_natsuki", "scenes_yuri", "scenes_sayori", "clearall", "monika_deleted", "monika_reload",
        "seen_eyes", "final_letter", "true_ending", "monika_topics", "tried_skip"]
# Moments only the running game shows (the poem game's score and timing, the weekend in one run).
LIVE_ONLY = ["perfect_sayori", "perfect_natsuki", "perfect_yuri", "perfect_monika", "fast_poem", "poetry_slam",
             "weekend_unbroken"]


def either(name, op, value):
    """Live or from the persistent file: either one unlocks it."""
    return {"any": [{"field": name, "op": op, "value": value}, {"field": name + "_file", "op": op, "value": value}]}


def live(name, op=">=", value=1):
    return {"field": name, "op": op, "value": value}


ACHIEVEMENTS = [
    # --- from DDLC Plus
    dict(id="start_a_new_game", title="Start a New Game", tier="silver", type="progression", origin=PLUS,
         description="Start a New Game: make it to Act 2.", condition=either("act", ">=", 2)),
    dict(id="perfect_sayori", title="Perfect! Sayori", tier="silver", origin=PLUS,
         description="Write a perfect poem for Sayori: all 20 words ones she loves.", condition=live("perfect_sayori")),
    dict(id="perfect_natsuki", title="Perfect! Natsuki", tier="silver", origin=PLUS,
         description="Write a perfect poem for Natsuki: all 20 words ones she loves.", condition=live("perfect_natsuki")),
    dict(id="perfect_yuri", title="Perfect! Yuri", tier="silver", origin=PLUS,
         description="Write a perfect poem for Yuri: all 20 words ones she loves.", condition=live("perfect_yuri")),
    dict(id="perfect_monika", title="Perfect! Monika", tier="silver", type="progression", origin=PLUS,
         description="Write a poem for Monika.", condition=live("perfect_monika")),
    dict(id="any_percent", title="Any% WR attempts", tier="silver", tags=["speedrun"], origin=PLUS,
         description="Finish writing a poem in under 20 seconds.", condition=live("fast_poem")),
    dict(id="poetry_slam", title="Doki Doki Poetry Slam", tier="silver", origin=PLUS,
         description="Take so long writing a poem in Act 1 or 2 that the music starts over (just over 2 minutes).",
         condition=live("poetry_slam")),
    dict(id="ruin_everything", title="Ruin everything", tier="gold", type="progression", origin=PLUS,
         description="Delete Monika's character file.", condition=either("monika_deleted", ">=", 1)),
    dict(id="never_be_real", title="She will never be real", tier="gold", origin=PLUS,
         description="Listen to 15 of Monika's topics in Act 3.", condition=either("monika_topics", ">=", 15)),
    dict(id="thank_you", title="Thank you", tier="diamond", type="win_condition", origin=PLUS,
         description="Reach the letter after the credits.", condition=either("final_letter", ">=", 1)),
    dict(id="dan_says_hi", title="Dan says hi", tier="diamond", tags=["playthrough"], origin=PLUS,
         description="See every girl's special scenes, then find Dan's note at the end.",
         condition=either("true_ending", ">=", 1)),
    dict(id="two_stocked", title="2-Stocked", tier="gold", tags=["playthrough"], origin=PLUS,
         description="Delete Monika's file in two playthroughs: reset the game after the ending and do it again.",
         condition={"field": "monika_deletions", "op": ">=", "value": 2}),
    # --- our own, replacing the 7 that need Plus (desktop, side stories, gallery, its quit prompt)
    dict(id="parfait_girls", title="Parfait Girls", tier="gold", tags=["playthrough"], origin=OURS,
         description="See all three of Natsuki's special scenes.", condition=either("scenes_natsuki", ">=", 3)),
    dict(id="portrait_of_markov", title="Portrait of Markov", tier="gold", tags=["playthrough"], origin=OURS,
         description="See all three of Yuri's special scenes.", condition=either("scenes_yuri", ">=", 3)),
    dict(id="dear_sunshine", title="Dear Sunshine", tier="gold", tags=["playthrough"], origin=OURS,
         description="See all three of Sayori's special scenes.", condition=either("scenes_sayori", ">=", 3)),
    dict(id="nice_weekend", title="Have a Nice Weekend!", tier="gold", type="missable", origin=OURS,
         description="Stay with Yuri for the whole weekend without closing the game.",
         condition=live("weekend_unbroken")),
    dict(id="nothing_to_fast_forward", title="Nothing to Fast-Forward To", tier="silver", tags=["secret"], origin=OURS,
         description="Try to skip what Monika is saying in Act 3.", condition=either("tried_skip", ">=", 1)),
    dict(id="i_missed_you", title="I Missed You", tier="silver", tags=["secret"], origin=OURS,
         description="Close the game and come back to Monika four times in Act 3.",
         condition=either("monika_reload", ">=", 5)),
    dict(id="eye_contact", title="Eye Contact", tier="silver", tags=["luck", "secret"], origin=OURS,
         description="Catch the eyes after writing a poem in Act 2 (a 1 in 6 chance each poem, until you see them).",
         condition=either("seen_eyes", ">=", 1)),
]

LABELS = {
    "act": "persistent.playthrough (0 Act 1, 2 Act 2, 3 Act 3, 4 Act 4)",
    "scenes_natsuki": "Natsuki's special scenes seen (persistent.clear 0, 1, 4)",
    "scenes_yuri": "Yuri's special scenes seen (persistent.clear 2, 3, 5)",
    "scenes_sayori": "Sayori's special scenes seen (persistent.clear 6, 7, 8)",
    "clearall": "Every special scene seen (persistent.clearall)",
    "monika_deleted": "Monika's file deleted (persistent.monika_kill)",
    "monika_reload": "Act 3 starts (persistent.monika_reload)",
    "seen_eyes": "The Act 2 eyes scare seen (persistent.seen_eyes)",
    "final_letter": "The letter after the credits reached (autoload postcredits_loop)",
    "true_ending": "The letter reached with every special scene seen (Dan's note)",
    "monika_topics": "Monika's Act 3 topics heard (ch30_<n> labels run)",
    "tried_skip": "Tried to skip in Act 3 (label ch30_noskip run)",
    "perfect_sayori": "A finished poem worth 60 to Sayori (+5 when she's the chapter 1 pick)",
    "perfect_natsuki": "A finished poem worth 60 to Natsuki (+5 when she's the chapter 1 pick)",
    "perfect_yuri": "A finished poem worth 60 to Yuri (+5 when she's the chapter 1 pick)",
    "perfect_monika": "The Act 3 poem finished",
    "fast_poem": "A poem finished within 20 s of its first page",
    "poetry_slam": "A poem in Act 1 or 2 still open after 123 s (the music is 122.65 s)",
    "weekend_unbroken": "Yuri's weekend watched from its first lines to 1440 in one run of the game",
    "monika_deleted_at": "When Monika's file was deleted (persistent._changed): one value per playthrough",
}


def build() -> dict:
    fields = {}
    for name in KEPT + LIVE_ONLY + ["monika_deleted_at"]:
        fields[name] = {"src": "memory", "ddlc": name, "verified": True, "label": LABELS[name]}
    for name in KEPT + ["monika_deleted_at"]:
        fields[name + "_file"] = {"src": "persistent", "key": name, "verified": True,
                                  "label": LABELS[name] + " (persistent file)"}
    fields["monika_deletions"] = {"src": "counter", "mode": "distinct", "from": ["monika_deleted_at", "monika_deleted_at_file"],
                                  "verified": True, "label": "Different playthroughs in which Monika's file was deleted"}
    out = []
    for a in ACHIEVEMENTS:
        entry = dict(a)
        entry["icon"] = f"icons/ddlc/{a['id']}.png"
        leaves = []

        def walk(c):
            if "field" in c:
                leaves.append(c["field"])
            for k in ("any", "all"):
                for x in c.get(k, []):
                    walk(x)
        walk(a["condition"])
        entry["needs"] = leaves
        out.append(entry)
    assert len(out) == 19 and len({a["id"] for a in out}) == 19
    for a in out:
        for f in a["needs"]:
            assert f in fields, (a["id"], f)
    return {
        "id": "ddlc",
        "name": "Doki Doki Literature Club!",
        "site_name": "Doki Doki Literature Club! (2017)",        # the free original, not Plus
        "set_origin": {"kind": "adapted", "from": "remaster"},   # the label on the site (set_origin.py)
        # Team Salvato's permission (email, Nov 26 2026): the official art and the four girls may be used in
        # the badges, non-commercially, with this credit shown wherever the badges are.
        "art_credit": "Doki Doki Literature Club! \u00a9 Team Salvato",
        "steam_appid": 698780,
        "process": {"names": ["DDLC.exe", "DDLC"], "pointer_size": 4},
        "engine": "ddlc",
        "notes": ("The free 2017 original, which never had achievements: the 19 achievements of Doki Doki Literature "
                  "Club Plus! (2021). 12 exist in the original as they are; the 7 that need Plus's desktop, side "
                  "stories, gallery or quit prompt are replaced by 7 of our own. Read live from the running game "
                  "(renpy_live.py: the game's own Python variables) and from its persistent file. Built by "
                  "tools/make_ddlc_set.py."),
        "save_dirs": {"windows": ["%APPDATA%/RenPy/DDLC-1454445547"],
                      "macos": ["~/Library/RenPy/DDLC-1454445547"],
                      "linux": ["~/.renpy/DDLC-1454445547"],
                      "proton_relative": "pfx/drive_c/users/steamuser/AppData/Roaming/RenPy/DDLC-1454445547"},
        "sources": {"persistent": {"file": "persistent", "format": "ddlc_persistent"}},
        "fields": fields,
        "achievements": out,
    }


if __name__ == "__main__":
    game = build()
    path = HERE / "sets" / "ddlc.json"
    path.write_text(json.dumps(game, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{path}: {len(game['achievements'])} achievements")
