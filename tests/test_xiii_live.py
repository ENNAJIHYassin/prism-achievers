# SPDX-License-Identifier: GPL-3.0-or-later
"""xiii_live.Engine against a fake XIII process laid out like the real one (offsets from the game)."""
import struct
import unittest

import test_unreal_objects as T
from prism.readers import unreal_objects as U
from prism.readers import xiii_live

PROPS = [("Pawn", "Health", "IntProperty", 0x2b4), ("Pawn", "PawnKiller", "ObjectProperty", 0x4c0),
         ("Pawn", "HitDamageType", "ClassProperty", 0x350), ("Pawn", "LastBoneHit", "NameProperty", 0x498),
         ("Pawn", "Weapon", "ObjectProperty", 0x280), ("Pawn", "Controller", "ObjectProperty", 0x1f0),
         ("Actor", "Inventory", "ObjectProperty", 0x90),
         ("Inventory", "Charge", "IntProperty", 0x208), ("Controller", "Enemy", "ObjectProperty", 0x200),
         ("GameInfo", "Difficulty", "ByteProperty", 0x1f0), ("Weapon", "ReloadCount", "ByteProperty", 0x300),
         ("PlayerController", "bAltFire", "ByteProperty", 0x213), ("Actor", "DrawType", "ByteProperty", 0x3b),
         ("XIIIPlayerController", "HookUsed", "ObjectProperty", 0x220),
         ("XIIIPlayerController", "fTyrolSpeed", "FloatProperty", 0x224), ("Actor", "Physics", "ByteProperty", 0x38),
         ("Weapon", "AmmoType", "ObjectProperty", 0x310), ("Ammunition", "AmmoAmount", "IntProperty", 0x40)]
SKILLS = ["BreathSkill", "SniperSkill", "StunningSkill", "SixSenseSkill", "DualWeaponSkill", "FirstAidSkill",
          "SilentWalkSkill", "PickLockSkill"]
SUPER = {"Actor": "Object", "Pawn": "Actor", "XIIIPawn": "Pawn", "XIIIPlayerPawn": "XIIIPawn", "BaseSoldier": "Pawn",
         "Inventory": "Actor", "Weapon": "Inventory", "magnum": "Weapon", "MedKit": "Inventory", "Controller": "Actor",
         "IAController": "Controller", "Info": "Actor", "GameInfo": "Info", "XIIIGameInfo": "GameInfo",
         "Level": "Object", "DamageType": "Object", "DTGunned": "DamageType", "DTStunned": "DamageType", "Fists": "Weapon",
         "DTFisted": "DamageType", "Casque": "Inventory", "PlayerController": "Controller",
         "XIIIPlayerController": "PlayerController", "Mover": "Actor", "BreakableMover": "Mover",
         "XIIIDocuments": "Inventory", "MangousteSSH1": "Pawn", "TKnife": "Weapon", "Hook": "Actor", "Arbalete": "Weapon",
         "Prock01a": "Object", "Sanc02a": "Object", "Ammunition": "Inventory", **{k: "Inventory" for k in SKILLS}}


class FakeXIII(T.FakeUnreal):
    def build(self):
        A = lambda r: self.BASE + r                                         # noqa: E731
        extra = list(SUPER) + [p[1] for p in PROPS] + [p[2] for p in PROPS] + \
            ["X Head", "X Spine1", "Plage01", "Banque01", "PRock01a", "MyLevel", "Player0", "Game0", "Medkit0", "Wep0", "Fists0", "Helmet0",
             "PC0", "Docs0", "Ammo0", "BM0", "BM1", "Boss0", "Knife0", "Hook0", "FloatProperty", "Bow0", "Plage00", "MapCredits", "MapMenu", "SSH102b"] + [f"S{k}" for k in SKILLS] + \
            [f"Soldier{i}" for i in range(8)] + [f"IA{i}" for i in range(8)]
        for n in extra:
            if n not in self.names:
                self.names.append(n)
        ix = {n: i for i, n in enumerate(self.names)}
        entries = []
        for i, n in enumerate(self.names):
            e = A(self.alloc(64))
            self.w(e, "<III", i, 0, 0)
            self.put(e + 13, (n + "\0").encode())
            entries.append(e)
        objs = []

        def obj(name, cls, outer, size=0x80):
            a = A(self.alloc(size))
            objs.append([a, name, cls, outer])
            return a
        for n, c, o in [("Core", "Package", None), ("Class", "Class", "Core"), ("Package", "Class", "Core"),
                        ("Object", "Class", "Core"), ("IntProperty", "Class", "Core"), ("ObjectProperty", "Class", "Core"),
                        ("ClassProperty", "Class", "Core"), ("NameProperty", "Class", "Core"),
                        ("ByteProperty", "Class", "Core"), ("Engine", "Package", None), ("Plage01", "Package", None),
                        ("Banque01", "Package", None), ("PRock01a", "Package", None), ("Plage00", "Package", None),
                        ("MapCredits", "Package", None), ("MapMenu", "Package", None), ("SSH102b", "Package", None),
                        ("FloatProperty", "Class", "Core")]:
            obj(n, c, o)
        for n in SUPER:
            obj(n, "Class", "Engine")
        props = [(obj(n, t, c), o) for c, n, t, o in PROPS]
        for i in range(80):
            obj(f"N{i % 200}", "Object", "Engine")
        level = obj("MyLevel", "Level", "Plage01")
        self.game = obj("Game0", "XIIIGameInfo", "MyLevel", 0x400)
        self.player = obj("Player0", "XIIIPlayerPawn", "MyLevel", 0x600)
        self.wep = obj("Wep0", "magnum", "MyLevel", 0x400)
        self.fists = obj("Fists0", "Fists", "MyLevel", 0x400)
        self.medkit = obj("Medkit0", "MedKit", "MyLevel", 0x300)
        self.helmet = obj("Helmet0", "Casque", "MyLevel", 0x300)
        self.pc = obj("PC0", "XIIIPlayerController", "MyLevel", 0x300)
        self.skills = [obj(f"S{k}", k, "MyLevel", 0x300) for k in SKILLS]
        self.docs = obj("Docs0", "XIIIDocuments", "MyLevel", 0x300)
        self.ammo = obj("Ammo0", "Ammunition", "MyLevel", 0x100)
        self.movers = [obj(f"BM{i}", "BreakableMover", "MyLevel", 0x300) for i in range(2)]
        self.boss = obj("Boss0", "MangousteSSH1", "MyLevel", 0x600)
        self.knife = obj("Knife0", "TKnife", "MyLevel", 0x300)
        self.hook = obj("Hook0", "Hook", "MyLevel", 0x100)
        self.bow = obj("Bow0", "Arbalete", "MyLevel", 0x300)
        self.soldiers = [obj(f"Soldier{i}", "BaseSoldier", "MyLevel", 0x600) for i in range(8)]
        self.ctrls = [obj(f"IA{i}", "IAController", "MyLevel", 0x300) for i in range(8)]
        addr = {}
        for a, n, c, o in objs:
            addr.setdefault(n, a)
        self.addr = addr
        for k, (a, n, c, o) in enumerate(objs):
            self.w(a, "<10I", 0xDEAD, k, 0, 0, 0, 0, addr[o] if o else 0, 0, ix[n], addr[c])
        self.w(level + 0x18, "<I", addr["Plage01"])
        self.level = level
        for n, s in SUPER.items():
            self.w(addr[n] + 0x28, "<I", addr[s])
        for a, o in props:
            self.w(a + 0x34, "<I", o)
        self.ix = ix
        self.w(self.game + 0x1f0, "<B", 2)
        self.w(self.player + 0x2b4, "<i", 150)
        self.w(self.player + 0x280, "<I", self.wep)
        self.w(self.wep + 0x300, "<B", 6)
        self.w(self.wep + 0x310, "<I", self.ammo)
        self.w(self.ammo + 0x40, "<i", 18)                             # spare revolver ammo
        self.w(self.player + 0x1f0, "<I", self.pc)
        self.w(self.boss + 0x2b4, "<i", 300)
        self.w(self.player + 0x38, "<B", 1)                           # walking
        for m in self.movers:
            self.w(m + 0x3b, "<B", 8)                                # drawn (a static mesh)
        for s, c in zip(self.soldiers, self.ctrls):
            self.w(s + 0x2b4, "<i", 100)
            self.w(s + 0x1f0, "<I", c)
        table = A(self.alloc(4 * len(objs)))
        self.w(table, f"<{len(objs)}I", *[o[0] for o in objs])
        nt = A(self.alloc(4 * len(entries)))
        self.w(nt, f"<{len(entries)}I", *entries)
        go, gn = A(self.alloc(12)), A(self.alloc(12))
        self.w(go, "<III", table, len(objs), len(objs))
        self.w(gn, "<III", nt, len(entries), len(entries))
        self.w(self.BASE + 0x3C, "<I", 0x80)
        exp = self.alloc(0x40)
        syms = [U.EXPORT_NAMES, U.EXPORT_OBJECTS]
        strs = [self.alloc(128) for _ in syms]
        for r, s in zip(strs, syms):
            self.put(A(r), s.encode() + b"\0")
        fu, nm, od = self.alloc(8), self.alloc(8), self.alloc(4)
        self.w(A(fu), "<II", gn - self.BASE, go - self.BASE)
        self.w(A(nm), "<II", *strs)
        self.w(A(od), "<HH", 0, 1)
        self.w(self.BASE + 0x80 + 0x78, "<I", exp)
        self.w(A(exp) + 0x18, "<IIII", 2, fu, nm, od)
        return self

    def kill(self, i, bone="X Head", dmg="DTGunned"):
        s = self.soldiers[i]
        self.w(s + 0x2b4, "<i", 0)
        self.w(s + 0x4c0, "<I", self.player)
        self.w(s + 0x350, "<I", self.addr[dmg])
        self.w(s + 0x498, "<I", self.ix[bone])


class Live(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.store = Path(tempfile.mkdtemp()) / "xiii.playthrough.json"
        self.g = FakeXIII().build()
        self.e = xiii_live.Engine(self.g, start_thread=False, store=self.store)
        self.assertTrue(self.e.ok, self.e.error)
        self.t = 100.0

    def step(self, dt=0.2):
        self.t += dt
        self.e.step(self.t)

    def stat(self, k):
        return self.e.read({"stat": k})

    def test_kills_by_name(self):
        self.step(2)
        self.assertEqual(self.stat("difficulty"), 2)
        self.assertEqual(self.e.run["level"], "plage01")
        self.step(5)                                  # past the level's opening seconds
        for i in range(3):
            self.g.kill(i)
            self.step()
        self.g.kill(3, bone="X Spine1")
        self.step()
        self.assertEqual(self.stat("kills"), 4)
        self.assertEqual(self.stat("headshots_level_max"), 3)
        self.assertEqual(self.stat("cowboy_max"), 4)          # all with the magnum
        self.assertEqual(self.stat("unseen_streak_max"), 4)   # nobody had spotted us
        self.assertEqual(self.stat("clean_kill_streak_max"), 4)

    def test_spotted_and_hurt_break_streaks(self):
        self.step(2)                                  # the level is seen
        self.step(5)                                  # and its opening seconds are over
        self.g.w(self.g.ctrls[0] + 0x200, "<I", self.g.player)   # soldier 0 has spotted us
        self.step()
        self.g.kill(0)
        self.step()
        self.g.w(self.g.player + 0x2b4, "<i", 90)                  # hurt
        self.step()
        self.g.kill(1)
        self.step()
        self.assertEqual(self.stat("unseen_streak_max"), 1)
        self.assertEqual(self.stat("clean_kill_streak_max"), 1)

    def test_medkit_and_knockout(self):
        self.step(2)                                  # the level is seen
        self.step(5)                                  # and its opening seconds are over
        self.g.w(self.g.player + 0x90, "<I", self.g.medkit)
        self.g.w(self.g.medkit + 0x208, "<i", 1)
        self.step()
        self.assertEqual(self.stat("medkits_found"), 1)
        self.g.w(self.g.player + 0x280, "<I", self.g.fists)
        s = self.g.soldiers[5]
        self.g.w(s + 0x350, "<I", self.g.addr["DTStunned"])        # knocked out, still alive
        self.step()
        self.assertEqual(self.stat("fist_ko_streak_max"), 1)


    def test_finish_him(self):
        self.step(2)
        self.step(5)
        s = self.g.soldiers[2]
        self.g.w(s + 0x90, "<I", self.g.helmet)                    # wearing a helmet
        self.step()
        self.g.w(s + 0x90, "<I", 0)                                 # shot off
        self.step()
        self.g.w(self.g.player + 0x280, "<I", self.g.fists)
        self.g.kill(2, bone="X Spine1", dmg="DTFisted")
        self.step()
        self.assertEqual(self.stat("finish_him"), 1)

    def test_all_skills(self):
        self.step(2)
        prev = self.g.player
        for node in self.g.skills:                                  # chain them all into the inventory
            self.g.w(prev + 0x90, "<I", node)
            prev = node
        self.step(5)
        self.assertEqual(self.stat("skills_learned"), 8)

    def test_spring_break(self):
        self.step(2)
        self.g.w(self.g.movers[0] + 0x3b, "<B", 0)
        self.step(1.5)
        self.assertEqual(self.stat("spring_break"), 0)                  # one left
        self.g.w(self.g.movers[1] + 0x3b, "<B", 0)
        self.step(1.5)
        self.assertEqual(self.stat("spring_break"), 1)

    def test_skills_and_documents_already_carried(self):
        self.step(2)
        self.g.w(self.g.player + 0x90, "<I", self.g.docs)
        self.g.w(self.g.docs + 0x208, "<i", 5)                          # loaded with the level: not picked up
        self.g.w(self.g.docs + 0x90, "<I", self.g.skills[0])            # and 2 skills
        self.g.w(self.g.skills[0] + 0x90, "<I", self.g.skills[1])
        self.step(1)                                                    # seen while the level loads
        self.step(5)
        self.assertEqual(self.stat("skills_learned"), 2)
        self.assertEqual(self.e.read({"stat": f"docs:{self.e.run['level']}"}), 0)

    def finish_level(self, to="Banque01"):
        self.g.w(self.g.level + 0x18, "<I", self.g.addr[to])          # on to the next map: this one is done
        self.step(1.5)

    def test_levels_finished_and_timed_from_memory(self):
        self.step(2)
        self.step(60)
        self.assertEqual(self.stat("done:plage01"), 0)
        self.finish_level("Banque01")                                  # straight on to the next level
        self.assertEqual(self.stat("done:plage01"), 1)
        self.assertAlmostEqual(self.stat("secs:plage01"), 61.5, delta=1)
        self.assertIsNone(self.stat("secs:banque01"))

    def test_quitting_to_the_menu_finishes_nothing(self):
        self.step(2)
        self.step(60)
        self.finish_level("MapMenu")
        self.assertEqual(self.stat("done:plage01"), 0)
        self.assertEqual(self.stat("credits"), 0)

    def test_credits_after_the_last_level(self):
        self.step(2)
        self.step(30)
        self.finish_level("MapCredits")
        self.assertEqual((self.stat("credits"), self.stat("done:plage01")), (1, 1))

    def test_level_time_counts_from_the_last_respawn(self):
        self.step(2)
        self.step(100)
        self.g.w(self.g.player + 0x2b4, "<i", 0)                        # XIII dies...
        self.step()
        self.assertEqual(self.stat("deaths"), 1)
        self.e._player = None                                           # ...and the checkpoint loads him again
        self.g.w(self.g.player + 0x2b4, "<i", 150)
        self.step()
        self.step(40)
        self.finish_level("Banque01")
        self.assertAlmostEqual(self.stat("secs:plage01"), 41.5, delta=1)

    def test_kill_while_hooked_and_on_a_zipline(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.pc + 0x220, "<I", self.g.hook)                 # hanging from the hook
        self.g.w(self.g.player + 0x38, "<B", 2)                        # off the ground
        self.g.kill(0)
        self.step()
        self.assertEqual(self.stat("hook_kills"), 1)
        self.g.w(self.g.pc + 0x220, "<I", 0)
        self.g.w(self.g.pc + 0x224, "<f", 900.0)                       # sliding down a zip line
        self.g.kill(1)
        self.step()
        self.assertEqual(self.stat("zipline_kills"), 1)

    # The Mongoose: his death is scripted (not a kill), so the challenge is about his level, SSH102b.
    def mongoose_fight(self, medkits=4, fullmedkits=3):
        self.finish_level("SSH102b")
        self.step(5)                                                   # past the level's opening seconds
        self.carry(medkits)
        self.step()

    def carry(self, medkits):
        """What XIII carries: fists, then the medkits (their charge)."""
        self.g.w(self.g.player + 0x90, "<I", self.g.fists)
        self.g.w(self.g.fists + 0x90, "<I", self.g.medkit)
        self.g.w(self.g.medkit + 0x90, "<I", 0)
        self.g.w(self.g.medkit + 0x208, "<i", medkits)

    def heal(self, times=1):
        for _ in range(times):
            charge = struct.unpack("<i", self.g.read(self.g.medkit + 0x208, 4))[0]
            self.g.w(self.g.medkit + 0x208, "<i", charge - 1)
            self.step()

    def test_mongoose_beaten_healing_five_times(self):
        self.mongoose_fight(medkits=8)
        self.heal(5)
        self.finish_level("MapCredits")
        self.assertEqual((self.stat("done:ssh102b"), self.stat("mongoose_few_heals")), (1, 1))

    def test_mongoose_six_heals_is_too_many(self):
        self.mongoose_fight(medkits=8)
        self.heal(6)
        self.finish_level("MapCredits")
        self.assertEqual((self.stat("done:ssh102b"), self.stat("mongoose_few_heals")), (1, 0))

    def test_mongoose_heals_count_again_after_dying(self):
        self.mongoose_fight(medkits=8)
        self.heal(6)                                                   # a bad attempt...
        self.g.w(self.g.player + 0x2b4, "<i", 0)                        # ...he gets you
        self.step()
        self.e._player = None                                           # the checkpoint loads XIII again
        self.g.w(self.g.player + 0x2b4, "<i", 150)
        self.carry(7)
        self.step()
        self.heal(2)
        self.finish_level("MapCredits")
        self.assertEqual(self.stat("mongoose_few_heals"), 1)

    def test_the_level_ending_isnt_healing(self):
        self.mongoose_fight(medkits=8)
        self.heal(5)
        self.g.w(self.g.player + 0x90, "<I", 0)                         # the level ends: the inventory is emptied
        self.step()
        self.finish_level("MapCredits")
        self.assertEqual(self.stat("mongoose_few_heals"), 1)

    def test_an_error_is_recorded_once_not_hidden(self):
        for _ in range(2):                                             # the same bug every tick...
            try:
                {}["offset"]
            except KeyError as e:
                self.e._report(e)
        self.assertEqual(len(self.e.errors), 1)                        # ...is reported once
        self.assertIn("KeyError at test_xiii_live.py line", self.e.errors[0])

    def revolver_kill(self, i, in_cylinder, spare, bone="X Head"):
        self.g.w(self.g.wep + 0x300, "<B", in_cylinder)
        self.g.w(self.g.ammo + 0x40, "<i", spare)
        self.g.kill(i, bone=bone)
        self.step()

    def test_last_bullet_means_no_ammo_left_at_all(self):
        self.step(2)
        self.step(5)
        self.revolver_kill(0, in_cylinder=0, spare=12)                 # last in the cylinder, but more to reload
        self.assertEqual(self.stat("last_bullet_kills"), 0)
        self.revolver_kill(1, in_cylinder=2, spare=0)                  # no spares, but still bullets loaded
        self.assertEqual(self.stat("last_bullet_kills"), 0)
        self.revolver_kill(2, in_cylinder=0, spare=0, bone="X Spine1")  # the very last bullet, in the body
        self.assertEqual(self.stat("last_bullet_kills"), 0)
        self.revolver_kill(3, in_cylinder=0, spare=0)                  # the very last bullet, in the head
        self.assertEqual(self.stat("last_bullet_kills"), 1)

    def carry_docs(self, n):
        self.g.w(self.g.player + 0x90, "<I", self.g.fists)
        self.g.w(self.g.fists + 0x90, "<I", self.g.docs if n else 0)
        self.g.w(self.g.docs + 0x90, "<I", 0)
        self.g.w(self.g.docs + 0x208, "<i", n)
        self.step()

    def test_documents_count_once_per_level(self):
        self.step(2)
        self.step(5)
        level = self.e.run["level"]
        self.carry_docs(0)
        self.carry_docs(1)                                             # picked one up
        self.assertEqual(self.e.read({"stat": f"docs:{level}"}), 1)
        self.g.w(self.g.player + 0x2b4, "<i", 0)                       # killed...
        self.step()
        self.e._player = None                                          # ...the checkpoint: back before the pickup
        self.g.w(self.g.player + 0x2b4, "<i", 150)
        self.carry_docs(0)
        self.carry_docs(1)                                             # the same document again
        self.assertEqual(self.e.read({"stat": f"docs:{level}"}), 1)
        self.carry_docs(2)                                             # a second one in this level
        self.assertEqual(self.e.read({"stat": f"docs:{level}"}), 2)
        self.assertEqual(self.e.read({"stat": "docs:amos01"}), 0)      # other levels: none

    def test_other_levels_dont_count(self):
        self.step(2)
        self.step(30)
        self.finish_level("Banque01")
        self.assertEqual(self.stat("mongoose_few_heals"), 0)

    def test_asylum_unarmed_and_by_a_thread(self):
        self.finish_level("PRock01a")                                  # arrive in the asylum
        self.step(5)
        self.g.w(self.g.player + 0x280, "<I", self.g.fists)
        for i in range(5):
            self.g.kill(i, dmg="DTFisted")
            self.step()
        self.g.w(self.g.player + 0x2b4, "<i", 4)                       # barely alive
        self.step()
        self.finish_level("Banque01")
        self.assertEqual(self.stat("unarmed_asylum"), 1)
        self.assertEqual(self.stat("by_a_thread"), 1)

    def test_iron_will_streak(self):
        self.step(2)
        self.step(5)
        self.finish_level("PRock01a")
        self.step(5)
        self.finish_level("Banque01")
        self.assertEqual(self.stat("clean_level_streak_max"), 2)

    def test_normal_runs_dont_count(self):
        self.g.w(self.g.game + 0x1f0, "<B", 1)                         # Normal
        self.step(2)
        self.step(5)
        self.finish_level()
        self.assertEqual(self.stat("clean_level_streak_max"), 0)
        self.assertEqual(self.stat("untouched_levels"), 1)             # the base game one still counts

    def revive(self, i):
        s = self.g.soldiers[i]                                         # the level reloads: he's back
        self.g.w(s + 0x2b4, "<i", 100)
        self.e._dead.discard(s)

    def test_robin_hood_counts_each_enemy_once(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.player + 0x280, "<I", self.g.bow)
        for i in range(3):
            self.g.kill(i)
            self.step()
        self.assertEqual(self.stat("crossbow_headshots"), 3)
        self.revive(0)                                                 # reload, kill the same guard again
        self.step()
        self.g.kill(0)
        self.step()
        self.assertEqual(self.stat("crossbow_headshots"), 3)
        again = xiii_live.Engine(self.g, start_thread=False, store=self.store)   # app restarted
        self.assertEqual(again.read({"stat": "crossbow_headshots"}), 3)

    def test_new_game_starts_a_new_playthrough(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.player + 0x280, "<I", self.g.bow)
        self.g.kill(0)
        self.step()
        self.assertEqual(self.stat("crossbow_headshots"), 1)
        self.e._enter("mapmenu", self.t)                               # back to the menu, then a new game
        self.e._enter("plage00", self.t)
        self.assertEqual(self.stat("crossbow_headshots"), 0)

    def test_last_word(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.pc + 0x213, "<B", 1)                        # alt fire held
        for shot in range(6):
            self.g.w(self.g.wep + 0x300, "<B", 5 - shot)            # one round leaves the cylinder
            s = self.g.soldiers[shot]
            self.g.w(s + 0x2b4, "<i", 60)                            # ... and hits someone
            self.step()
        self.assertEqual(self.stat("last_word"), 1)


if __name__ == "__main__":
    unittest.main()
