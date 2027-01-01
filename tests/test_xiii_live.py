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
         ("Controller", "bAltFire", "ByteProperty", 0x213), ("Actor", "StaticMesh", "ObjectProperty", 0xc0), ("BreakableMover", "BreakedStaticMesh", "ObjectProperty", 0x1f0),
         ("Pawn", "bPrisonner", "BoolProperty", 0x1f8), ("HelicoDeco", "Health", "IntProperty", 0x1f0),
         ("XIIIPlayerController", "bHooked", "BoolProperty", 0x220),
         ("Hook", "HookPoint", "StructProperty", 0xe0), ("Actor", "Physics", "ByteProperty", 0x38),
         ("Weapon", "AmmoType", "ObjectProperty", 0x310), ("Ammunition", "AmmoAmount", "IntProperty", 0x40),
         ("Actor", "Location", "StructProperty", 0xb0), ("LevelInfo", "TimeSeconds", "FloatProperty", 0x1f8),
         ("Pawn", "SpeedFactorLimit", "FloatProperty", 0x2f0), ("Mover", "KeyNum", "ByteProperty", 0x1e0),
         ("LevelInfo", "bAllowCheat", "BoolProperty", 0x200), ("PlayerController", "bCheatFlying", "BoolProperty", 0x224)]
MACHINES = ["XIIIMover8", "XIIIMover11", "XIIIMoverVarTime1", "XIIIMoverVarTime2", "XIIIMoverVarTime3", "XIIIMoverVarTime5",
            "XIIIMover3"]                                               # (the last one is a drawer)
SKILLS = ["BreathSkill", "SniperSkill", "StunningSkill", "SixSenseSkill", "DualWeaponSkill", "FirstAidSkill",
          "SilentWalkSkill", "PickLockSkill"]
SUPER = {"Actor": "Object", "Pawn": "Actor", "XIIIPawn": "Pawn", "XIIIPlayerPawn": "XIIIPawn", "BaseSoldier": "Pawn",
         "Inventory": "Actor", "Weapon": "Inventory", "magnum": "Weapon", "MedKit": "Inventory", "Controller": "Actor",
         "IAController": "Controller", "Info": "Actor", "GameInfo": "Info", "XIIIGameInfo": "GameInfo",
         "Level": "Object", "DamageType": "Object", "DTGunned": "DamageType", "DTStunned": "DamageType", "Fists": "Weapon",
         "DTFisted": "DamageType", "Casque": "Inventory", "PlayerController": "Controller",
         "XIIIPlayerController": "PlayerController", "Mover": "Actor", "BreakableMover": "Mover",
         "XIIIDocuments": "Inventory", "MangousteSSH1": "Pawn", "TKnife": "Weapon", "Hook": "Actor", "Arbalete": "Weapon",
         "PlayerStart": "Actor", "Porte": "Mover", "SMActorRotating": "Actor", "HelicoDeco": "Actor", "Colvert": "Pawn", "Shark": "Pawn",
         "DTH2HBlade": "DamageType", "DTHeadShot": "DamageType", "DTSureStunned": "DamageType", "DecoBottle": "Weapon",
         "DecoWBall": "Weapon", "FusilSnipe": "Weapon", "LevelInfo": "Info", "Suicided": "DamageType", "fell": "DamageType",
         "XIIIMover": "Mover", "XIIIMoverVarTime": "XIIIMover", "MangousteSSH1Controller": "IAController",
         "Prock01a": "Object", "Sanc02a": "Object", "Ammunition": "Inventory", **{k: "Inventory" for k in SKILLS}}


MIND = ["STA_init", "STA_Phase01_A_HideOut", "STA_Phase01_C_VaporTrouble", "STA_Phase02_E_Vapor", "STA_Phase03_B_FreeFight"]


class FakeXIII(T.FakeUnreal):
    def build(self):
        A = lambda r: self.BASE + r                                         # noqa: E731
        extra = list(SUPER) + [p[1] for p in PROPS] + [p[2] for p in PROPS] + \
            ["X Head", "X Spine1", "Plage01", "Banque01", "PRock01a", "MyLevel", "Player0", "Game0", "Medkit0", "Wep0", "Fists0", "Helmet0",
             "PC0", "Docs0", "Ammo0", "BM0", "BM1", "Boss0", "Knife0", "Hook0", "FloatProperty", "StructProperty", "BoolProperty", "StaticMesh", "State", "MeshOk", "MeshKC", "AMsacsable1", "Locked", "UnLocking", "PlayerTriggerToggle", "Closed", "Opening", "Tyroling", "PlayerWalking", "Door0", "Bag0", "Heli0", "Duck0", "Shark0", "Amos01", "SPADS01", "Bottle0", "Ball0", "Sniper0", "Start0", "Clock0", "Bow0", "Plage00", "MapCredits", "MapMenu", "SSH102b", "Amos01", "PRock03", "Bateau01", "Entry", *MACHINES, "Mind0", *MIND] + [f"S{k}" for k in SKILLS] + \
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
                        ("Amos01", "Package", None), ("PRock03", "Package", None), ("Bateau01", "Package", None),
                        ("Entry", "Package", None),
                        ("FloatProperty", "Class", "Core"), ("StructProperty", "Class", "Core"), ("BoolProperty", "Class", "Core"),
                        ("StaticMesh", "Class", "Engine"), ("State", "Class", "Core"), ("SPADS01", "Package", None)]:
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
        self.machines = {n: obj(n, n.rstrip("0123456789"), "MyLevel", 0x300) for n in MACHINES}
        self.mind = obj("Mind0", "MangousteSSH1Controller", "MyLevel", 0x300)
        self.boss = obj("Boss0", "MangousteSSH1", "MyLevel", 0x600)
        self.knife = obj("Knife0", "TKnife", "MyLevel", 0x300)
        self.start = obj("Start0", "PlayerStart", "MyLevel", 0x100)
        self.clock = obj("Clock0", "LevelInfo", "MyLevel", 0x300)
        self.mesh = {n: obj(n, "StaticMesh", "Engine") for n in ("MeshOk", "MeshKC", "AMsacsable1")}
        self.states = {n: obj(n, "State", "Engine") for n in ("Locked", "UnLocking", "PlayerTriggerToggle", "Closed", "Opening", "Tyroling",
                                                               "PlayerWalking", *MIND)}
        self.door = obj("Door0", "Porte", "MyLevel", 0x300)
        self.bag = obj("Bag0", "SMActorRotating", "MyLevel", 0x300)
        self.heli = obj("Heli0", "HelicoDeco", "MyLevel", 0x300)
        self.duck = obj("Duck0", "Colvert", "MyLevel", 0x600)
        self.shark = obj("Shark0", "Shark", "MyLevel", 0x600)
        self.bottle = obj("Bottle0", "DecoBottle", "MyLevel", 0x400)
        self.ball = obj("Ball0", "DecoWBall", "MyLevel", 0x400)
        self.sniper = obj("Sniper0", "FusilSnipe", "MyLevel", 0x400)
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
        self.w(self.player + 0x2f0, "<f", 1.0)
        self.w(self.player + 0x38, "<B", 1)                           # walking
        self.w(addr["bPrisonner"] + 0x64, "<I", 0x400)                  # which bit each one is
        self.w(addr["bHooked"] + 0x64, "<I", 0x20)
        self.w(addr["bAllowCheat"] + 0x64, "<I", 0x8)
        self.w(addr["bCheatFlying"] + 0x64, "<I", 0x10)
        for m in self.movers:
            self.w(m + 0xc0, "<I", self.mesh["MeshOk"])
            self.w(m + 0x1f0, "<I", self.mesh["MeshKC"])               # what it looks like broken
        self.w(self.bag + 0xc0, "<I", self.mesh["AMsacsable1"])
        for o, st in ((self.door, "Locked"), (self.bag, "Closed"), (self.pc, "PlayerWalking"), (self.mind, "STA_init")):
            frame = A(self.alloc(0x40))
            self.w(o + 0xc, "<I", frame)
            self.state(o, st)
        self.w(self.heli + 0x1f0, "<i", 1000)
        self.w(self.duck + 0x2b4, "<i", 1)
        self.w(self.shark + 0x2b4, "<i", 300)
        self.w(self.shark + 0xb0, "<3f", 9000.0, 0.0, 0.0)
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

    def state(self, obj, name):
        self.w(struct.unpack("<I", self.read(obj + 0xc, 4))[0] + 0x1c, "<I", self.states[name])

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
        now = struct.unpack("<f", self.g.read(self.g.clock + 0x1f8, 4))[0]
        self.g.w(self.g.clock + 0x1f8, "<f", now + dt)                 # the level's own clock
        self.e.step(self.t)

    def stat(self, k):
        return self.e.read({"stat": k})

    def test_cheats_only_where_a_level_allows_them(self):
        self.step(2)
        self.step(2)
        self.assertEqual(self.e.cheats(), [])
        self.g.w(self.g.clock + 0x200, "<I", 0x8)
        self.step(2)
        self.assertEqual(self.e.cheats(), ["cheats switched on"])
        self.g.w(self.g.clock + 0x200, "<I", 0)
        self.g.w(self.g.pc + 0x224, "<I", 0x10)
        self.step()
        self.assertEqual(self.e.cheats(), ["cheats switched on", "flying"])

    def test_collections_with_cheats_or_in_casual_mode_are_kept_apart(self):
        e = self.e
        e._collect("guns", "m60")
        e.set_fair(False)
        e._collect("guns", "bazooka")
        self.assertEqual(self.stat("guns_used"), 2)
        e.set_fair(True)
        self.assertEqual(self.stat("guns_used"), 1)
        e._cheated("cheats switched on")
        e._collect("guns", "kalash")
        self.assertEqual(self.stat("guns_used"), 3)
        again = xiii_live.Engine(self.g, start_thread=False, store=self.store)     # the next run, without cheats
        self.assertEqual(again.read({"stat": "guns_used"}), 1)
        again._collect("guns", "kalash")
        self.assertEqual(again.read({"stat": "guns_used"}), 2)
        casual = xiii_live.Engine(self.g, start_thread=False, store=self.store, fair=False)
        self.assertEqual(casual.read({"stat": "guns_used"}), 3)
        again.set_fair(False)
        self.assertEqual(again.read({"stat": "guns_used"}), 3)

    def test_a_kill_seen_together_with_flying_isnt_fair(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.pc + 0x224, "<I", 0x10)
        self.g.kill(0)
        self.step()
        self.assertEqual(self.stat("kills"), 1)
        self.assertEqual(self.e.playthrough["guns"], set())
        self.assertTrue(self.e.playthrough["guns_casual"])

    def test_a_body_that_became_something_else_isnt_flying(self):
        self.g.w(self.g.ctrls[0] + 0x224, "<I", 0x10)                  # the same place in a soldier's mind: other data
        self.e._look_for_flying(self.g.soldiers[0])
        self.g.w(self.g.player + 0x1f0, "<I", self.g.ctrls[0])
        self.e._look_for_flying(self.g.player)
        self.assertEqual(self.e.cheats(), [])
        self.g.w(self.g.player + 0x1f0, "<I", self.g.pc)
        self.g.w(self.g.pc + 0x224, "<I", 0x10)
        self.e._look_for_flying(self.g.player)
        self.assertEqual(self.e.cheats(), ["flying"])

    def test_a_cheat_from_before_the_app_was_started_again(self):
        e = xiii_live.Engine(self.g, start_thread=False, store=self.store, cheats=["flying"])
        e._collect("guns", "m60")
        self.assertEqual(e.cheats(), ["flying"])
        self.assertEqual(e.playthrough["guns"], set())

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
        self.g.w(self.g.movers[0] + 0xc0, "<I", self.g.mesh["MeshKC"])
        self.step(1.5)
        self.assertEqual(self.stat("spring_break"), 0)                  # one still whole
        self.g.w(self.g.movers[1] + 0xc0, "<I", self.g.mesh["MeshKC"])
        self.step(1.5)
        self.assertEqual(self.stat("spring_break"), 1)

    def test_the_punching_bag_leaks(self):
        self.finish_level("Amos01")
        self.step(2)
        self.assertEqual(self.stat("punching_bag"), 0)
        self.g.state(self.g.bag, "Opening")
        self.step(1.5)
        self.assertEqual(self.stat("punching_bag"), 1)

    def test_doors_unlocked(self):
        self.step(2)
        self.step()
        self.g.state(self.g.door, "UnLocking")
        self.step()
        self.assertEqual(self.stat("doors_unlocked"), 0)               # still at it
        self.g.state(self.g.door, "PlayerTriggerToggle")
        self.step()
        self.step(1.5)
        self.assertEqual(self.stat("doors_unlocked"), 1)

    def test_the_gunship_and_a_duck(self):
        self.step(2)
        self.g.w(self.g.heli + 0x1f0, "<i", 0)
        self.g.w(self.g.duck + 0x2b4, "<i", 0)
        self.step()
        self.assertEqual((self.stat("helicopter_down"), self.stat("ducks_shot"), self.stat("kills")), (1, 1, 0))

    def test_swimming_up_to_a_shark(self):
        self.finish_level("SPADS01")
        self.step(2)
        self.assertEqual(self.stat("shark_close"), 0)
        self.g.w(self.g.shark + 0xb0, "<3f", 200.0, 100.0, 0.0)
        self.step()
        self.assertEqual(self.stat("shark_close"), 1)

    def test_a_knockout_isnt_a_kill(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.player + 0x280, "<I", self.g.fists)
        self.g.kill(0, dmg="DTStunned")                                 # the game leaves them at -5885 health
        self.step()
        self.assertEqual([self.stat(k) for k in ("kills", "fist_ko_streak_max", "headshots_level_max")], [0, 1, 0])
        self.finish_level("Banque01")
        self.assertEqual(self.stat("pacifist_levels"), 1)

    def test_a_thrown_bottle_has_left_the_hand(self):
        self.step(2)
        self.g.w(self.g.player + 0x280, "<I", self.g.bottle)
        self.step()
        self.g.w(self.g.player + 0x280, "<I", self.g.fists)            # it broke on his head
        self.g.kill(0, dmg="DTSureStunned")
        self.step()
        self.g.kill(1, dmg="DTFisted")                                 # the next one was a punch
        self.step()
        self.assertEqual([self.stat(k) for k in ("improvised_kos", "improvised_kinds", "fist_ko_streak_max", "cue_ball_kos")],
                         [1, 1, 1, 0])
        self.g.w(self.g.player + 0x280, "<I", self.g.ball)
        self.step()
        self.g.kill(2, dmg="DTSureStunned")
        self.step()
        self.assertEqual((self.stat("cue_ball_kos"), self.stat("improvised_kinds")), (1, 2))
        again = xiii_live.Engine(self.g, start_thread=False, store=self.store)   # kept when the app restarts
        self.assertEqual(again.read({"stat": "improvised_kinds"}), 2)

    def test_a_gun_drawn_after_a_bottle_is_a_gun(self):
        self.step(2)
        self.g.w(self.g.player + 0x280, "<I", self.g.bottle)
        self.step()
        self.g.w(self.g.player + 0x280, "<I", self.g.wep)
        self.g.kill(0)
        self.step()
        self.assertEqual((self.stat("improvised_kos"), self.stat("guns_used")), (0, 1))

    def test_knocked_out_and_then_shot(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.soldiers[0] + 0x350, "<I", self.g.addr["DTStunned"])   # stunned, still breathing
        self.step()
        self.assertEqual((self.e.run["downs"], self.stat("kills")), (1, 0))
        self.g.kill(0)
        self.step()
        self.assertEqual((self.e.run["downs"], self.stat("kills")), (1, 1))

    def test_shooting_a_knocked_out_man_ends_the_run_of_fists(self):
        self.g.w(self.g.player + 0x280, "<I", self.g.fists)
        self.step()
        self.g.w(self.g.soldiers[0] + 0x350, "<I", self.g.addr["DTStunned"])
        self.step()
        self.assertEqual(self.e._fist_streak, 1)
        self.g.w(self.g.player + 0x280, "<I", self.g.wep)
        self.g.kill(0)
        self.step()
        self.assertEqual(self.e._fist_streak, 0)

    def test_a_level_from_a_checkpoint_breaks_a_streak(self):
        self.step(2)
        self.step(5)
        self.finish_level("Banque01")
        self.assertEqual(self.e._clean_levels, 1)
        self.e.run["whole"] = False
        self.step(5)
        self.finish_level("Amos01")
        self.assertEqual(self.e._clean_levels, 0)

    def test_barely_alive(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.player + 0x2b4, "<i", 1)
        self.step()
        self.finish_level("Banque01")
        self.assertEqual(self.stat("by_a_thread"), 1)

    def test_no_clock_no_time(self):
        self.e.off.pop("clock")
        self.step(2)
        self.step(5)
        self.finish_level("Banque01")
        self.assertEqual((self.stat("done:plage01"), self.stat("secs:plage01")), (1, None))

    def test_stabs_and_throws(self):
        self.step(2)
        self.g.w(self.g.player + 0x280, "<I", self.g.knife)
        self.g.w(self.g.soldiers[0] + 0xb0, "<3f", 70.0, 0.0, 0.0)
        self.g.kill(0, dmg="DTHeadShot")                               # the back of the head: that's how it's done
        self.step()
        self.g.w(self.g.soldiers[1] + 0xb0, "<3f", 1500.0, 0.0, 0.0)
        self.g.kill(1, dmg="DTHeadShot")
        self.step()
        self.assertEqual((self.stat("unseen_stabs"), self.stat("far_knife"), self.stat("guns_used")), (1, 17, 1))

    def test_a_kill_from_behind_a_hostage(self):
        self.step(2)
        self.g.kill(0)
        self.step()
        self.assertEqual(self.stat("hostage_kills"), 0)
        self.g.w(self.g.player + 0x1f8, "<I", 0x400)
        self.g.kill(1)
        self.step()
        self.assertEqual(self.stat("hostage_kills"), 1)

    def test_an_enemy_sniper_drops_his_rifle_as_he_dies(self):
        self.g.w(self.g.soldiers[0] + 0x280, "<I", self.g.sniper)
        self.step(2)
        self.g.w(self.g.player + 0x280, "<I", self.g.sniper)
        self.g.kill(0)
        self.g.w(self.g.soldiers[0] + 0x280, "<I", 0)
        self.step()
        self.assertEqual(self.stat("counter_sniper"), 1)

    def test_classes_a_level_brings_are_learned(self):
        for k in ("gunship_health", "broken_mesh"):                    # the menu: none of this is loaded yet
            self.e.off.pop(k)
        self.e.class_name = {a: n for a, n in self.e.class_name.items() if n not in ("HelicoDeco", "BreakableMover")}
        self.step(5)
        self.assertIn("gunship_health", self.e.off)
        self.step(1.5)
        self.g.w(self.g.heli + 0x1f0, "<i", 0)
        self.step()
        self.assertEqual(self.stat("helicopter_down"), 1)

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
        self.g.w(self.g.clock + 0x1f8, "<f", 0.0)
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
        self.finish_level("Bateau01")
        self.step(30)
        self.finish_level("MapCredits")
        self.assertEqual((self.stat("credits"), self.stat("done:bateau01")), (1, 1))

    def test_the_empty_map_between_levels_isnt_leaving(self):
        self.step(2)
        self.step(30)
        self.finish_level("Entry")                                     # what's there while the next level loads
        self.finish_level("Banque01")
        self.assertEqual(self.stat("done:plage01"), 1)

    def test_loading_another_save_finishes_nothing(self):
        self.step(2)
        self.step(30)
        self.finish_level("PRock01a")                                  # not the level that follows Brighton Beach
        self.assertEqual((self.stat("done:plage01"), self.stat("untouched_levels")), (0, 0))

    def test_the_opening_has_nobody_to_fight(self):
        self.finish_level("Plage00")
        self.step(30)
        self.finish_level("Plage01")
        self.assertEqual(self.stat("done:plage00"), 1)
        self.assertEqual([self.stat(k) for k in ("untouched_levels", "pacifist_levels", "unseen_levels")], [0, 0, 0])

    def die(self, dmg="fell"):
        self.g.w(self.g.player + 0x350, "<I", self.g.addr[dmg])
        self.g.w(self.g.player + 0x2b4, "<i", 0)
        self.step()

    def retry(self, x=0.0):
        """The level loads again, with XIII at its start (x=0) or at a checkpoint further on."""
        self.g.w(self.g.clock + 0x1f8, "<f", 0.0)
        self.g.w(self.g.player + 0xb0, "<3f", x, 0.0, 0.0)
        self.g.w(self.g.player + 0x2b4, "<i", 150)
        self.e._player = None
        self.step(1.5)

    def test_level_time_counts_deaths_and_checkpoints(self):
        self.step(2)
        self.step(100)
        self.die()
        self.assertEqual(self.stat("deaths"), 1)
        self.retry(x=5000)                                             # a checkpoint: the clock goes on
        self.step(40)
        self.finish_level("Banque01")
        self.assertAlmostEqual(self.stat("secs:plage01"), 143.5, delta=2)

    def test_starting_the_level_over_is_a_new_attempt(self):
        self.step(2)
        self.step(100)
        self.g.w(self.g.player + 0x2b4, "<i", 90)                      # hurt...
        self.step()
        self.die()
        self.retry()                                                   # ...but started over from the beginning
        self.step(40)
        self.finish_level("Banque01")
        self.assertAlmostEqual(self.stat("secs:plage01"), 41.5, delta=2)
        self.assertEqual(self.stat("untouched_levels"), 1)
        self.assertEqual(self.stat("clean_level_streak_max"), 0)       # he did die in this level

    def test_a_level_loaded_at_a_checkpoint_isnt_played_from_its_start(self):
        self.g.w(self.g.player + 0xb0, "<3f", 5000.0, 0.0, 0.0)
        self.step(2)
        self.step(30)
        self.finish_level("Banque01")
        self.assertEqual(self.stat("done:plage01"), 1)
        self.assertEqual([self.stat(k) for k in ("untouched_levels", "pacifist_levels", "unseen_levels")], [0, 0, 0])
        self.assertIsNone(self.stat("secs:plage01"))

    def test_the_level_ending_isnt_a_death(self):
        self.step(2)
        self.step(30)
        self.die("Suicided")                                           # how the game clears XIII away
        self.finish_level("Banque01")
        self.assertEqual((self.stat("deaths"), self.stat("clean_level_streak_max")), (0, 1))

    def test_bodies_already_there_arent_kills(self):
        self.g.kill(0)
        self.g.kill(1)
        self.step(2)                                                   # the app starts in the middle of a level
        self.assertEqual(self.stat("kills"), 0)
        self.g.kill(2)
        self.step()
        self.assertEqual(self.stat("kills"), 1)

    def test_someone_new_where_a_body_was(self):
        self.step(2)
        self.g.kill(0)
        self.step()
        self.g.w(self.g.soldiers[0] + 0x2b4, "<i", 100)                # the game gave his memory to a new guard
        self.step()
        self.g.kill(0)
        self.step()
        self.assertEqual(self.stat("kills"), 2)

    def test_kill_while_hooked_and_on_a_zipline(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.pc + 0x220, "<I", 0x20)                        # hanging from the hook
        self.g.w(self.g.player + 0x38, "<B", 2)                        # off the ground
        self.g.kill(0)
        self.step()
        self.assertEqual(self.stat("hook_kills"), 1)
        self.g.w(self.g.pc + 0x220, "<I", 0)                           # let go, still in the air
        self.g.kill(1)
        self.step()
        self.assertEqual((self.stat("hook_kills"), self.stat("zipline_kills")), (1, 0))
        self.g.state(self.g.pc, "Tyroling")                            # sliding down a zip line
        self.g.kill(2)
        self.step()
        self.g.state(self.g.pc, "PlayerWalking")
        self.g.kill(3)
        self.step()
        self.assertEqual(self.stat("zipline_kills"), 1)

    def test_swinging_from_hook_to_hook(self):
        self.g.w(self.g.player + 0x90, "<I", self.g.hook)              # the grapple, in his pockets
        self.step(2)
        self.g.w(self.g.pc + 0x220, "<I", 0x20)
        self.g.w(self.g.player + 0x38, "<B", 2)
        for x in (1000.0, 1000.0, 2000.0, 1000.0, 2000.0):             # the same hook again is no swing
            self.g.w(self.g.hook + 0xe0, "<3f", x, 0.0, 900.0)
            self.step()
        self.assertEqual(self.stat("hook_chain_max"), 3)
        self.g.w(self.g.player + 0x38, "<B", 1)                        # landed: from scratch
        self.step()
        self.assertEqual(self.e._hook_chain, 0)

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
        self.finish_level("Bateau01")
        self.assertEqual((self.stat("done:ssh102b"), self.stat("mongoose_few_heals")), (1, 1))

    def test_mongoose_six_heals_is_too_many(self):
        self.mongoose_fight(medkits=8)
        self.heal(6)
        self.finish_level("Bateau01")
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
        self.finish_level("Bateau01")
        self.assertEqual(self.stat("mongoose_few_heals"), 1)

    def test_the_level_ending_isnt_healing(self):
        self.mongoose_fight(medkits=8)
        self.heal(5)
        self.g.w(self.g.player + 0x90, "<I", 0)                         # the level ends: the inventory is emptied
        self.step()
        self.finish_level("Bateau01")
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
        self.finish_level("PRock03")
        self.assertEqual(self.stat("unarmed_asylum"), 1)
        self.assertEqual(self.stat("by_a_thread"), 1)

    def test_iron_will_streak(self):
        self.step(2)
        self.step(5)
        self.finish_level("Banque01")
        self.step(5)
        self.finish_level("Amos01")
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

    def fan(self, *looks):
        """The whole cylinder with the alternate fire, a round every 0.15 s. Each look: (rounds gone, damage seen,
        seconds since the look before)."""
        hp = self.g.soldiers[0] + 0x2b4
        self.g.w(hp, "<i", 5000)
        self.g.w(self.g.wep + 0x300, "<B", 6)
        self.g.w(self.g.pc + 0x213, "<B", 1)                        # alt fire held
        self.step(0.02)
        left = 6
        for rounds, damage, wait in looks:
            left -= rounds
            self.g.w(self.g.wep + 0x300, "<B", left)
            self.g.w(hp, "<i", struct.unpack("<i", self.g.read(hp, 4))[0] - damage)
            self.step(wait)
        self.step(0.5)
        return self.stat("last_word")

    def test_last_word(self):
        self.step(2)
        self.step(5)
        late, miss = [(1, 0, .13), (0, 100, .02)], [(1, 0, .02), (0, 0, .13)]      # its hit shows a look later, or never
        self.assertEqual(self.fan(*miss, *late * 5), 0)
        self.assertEqual(self.fan(*miss, *late * 3, (2, 200, .15)), 0)             # two at once don't make up for a miss
        self.assertEqual(self.fan(*late * 5, *miss), 0)
        self.assertEqual(self.fan(*late * 6), 1)

    def test_last_word_with_hits_seen_together(self):
        self.step(2)
        self.step(5)
        # An empty look between a shot and its hit, which then comes together with the next one's.
        self.assertEqual(self.fan(*[(1, 100, .15)] * 3, (1, 0, .02), (0, 0, .02), (1, 200, .12), (1, 100, .15)), 1)
        self.setUp()                                                   # a slow look: each hit comes with the next shot
        self.step(2)
        self.step(5)
        self.assertEqual(self.fan(*[(1, 100, .15)] * 3, (1, 0, .02), (0, 0, .02), (1, 100, .12), (0, 100, .02),
                                  (1, 100, .13)), 1)

    def test_leaving_a_level_unfinished_breaks_a_streak(self):
        self.step(2)
        self.step(5)
        self.finish_level("Banque01")
        self.assertEqual(self.e._clean_levels, 1)
        self.step(5)
        self.finish_level("PRock01a")                                  # another save, loaded in the middle of the bank
        self.assertEqual((self.e._clean_levels, self.e._no_heals), (0, 0))

    def test_a_checkpoint_is_one_without_the_clock_too(self):
        self.e.off.pop("clock")
        self.g.w(self.g.player + 0xb0, "<3f", 5000.0, 0.0, 0.0)
        self.step(2)
        self.step(5)
        self.finish_level("Banque01")
        self.assertEqual([self.stat(k) for k in ("untouched_levels", "pacifist_levels", "unseen_levels")], [0, 0, 0])

    def land_on(self, i, above=140.0, side=10.0):
        x, y, z = 300.0 * i, 500.0, 0.0
        self.g.w(self.g.soldiers[i] + 0xb0, "<3f", x, y, z)
        self.g.w(self.g.player + 0xb0, "<3f", x + side, y, z + above)
        self.step()
        self.g.w(self.g.player + 0xb0, "<3f", x + side, y, z + 20)      # he slides off as the man goes down
        self.g.kill(i, dmg="DTSureStunned", bone="X Spine1")
        self.step()

    def test_heads_up(self):
        self.g.w(self.g.player + 0x280, "<I", self.g.fists)
        self.step(2)
        self.step(5)
        self.land_on(0)
        self.assertEqual((self.stat("jump_kos"), self.stat("fist_ko_streak_max"), self.stat("kills")), (1, 0, 0))
        self.assertEqual(self.e.run["downs"], 1)
        self.assertEqual(self.e.run["weapons"], set())                 # nothing in his hand did it
        self.land_on(1, above=20)                                      # face to face: a blow
        self.land_on(2, side=400)                                      # from a ledge, some way off
        self.assertEqual((self.stat("jump_kos"), self.stat("fist_ko_streak_max")), (1, 2))

    def test_a_bottle_thrown_from_a_ledge_is_no_landing(self):
        self.step(2)
        self.step(5)
        self.g.w(self.g.soldiers[0] + 0xb0, "<3f", 0.0, 0.0, 0.0)
        self.g.w(self.g.player + 0xb0, "<3f", 10.0, 0.0, 140.0)
        self.g.w(self.g.player + 0x280, "<I", self.g.bottle)
        self.step()
        self.step()
        self.g.kill(0, dmg="DTSureStunned")
        self.step()
        self.assertEqual((self.stat("jump_kos"), self.stat("improvised_kos")), (0, 1))

    def test_fbi_machines(self):
        self.step(2)
        self.finish_level("Banque01")
        self.step(5)
        self.finish_level("Amos01")
        self.step(2)
        self.assertEqual((self.stat("fbi_gadgets"), self.stat("fbi_projector")), (0, 0))
        press = lambda n, k=1: (self.g.w(self.g.machines[n] + 0x1e0, "<B", k), self.step())     # noqa: E731
        press("XIIIMover3")                                            # a drawer
        press("XIIIMoverVarTime1")
        press("XIIIMoverVarTime1", 0)                                  # switched back: used all the same
        self.assertEqual((self.stat("fbi_gadgets"), self.stat("fbi_projector")), (1, 0))
        press("XIIIMover11")
        self.assertEqual((self.stat("fbi_gadgets"), self.stat("fbi_projector")), (2, 1))
        for n in ("XIIIMover8", "XIIIMoverVarTime2", "XIIIMoverVarTime3", "XIIIMoverVarTime5"):
            press(n)
        self.assertEqual(self.stat("fbi_gadgets"), 6)

    def mongoose(self, *doing):
        for d in doing:
            self.g.state(self.g.mind, d)
            self.step()

    def steamed(self):
        for limit in (0.5, 1.0):
            self.g.w(self.g.player + 0x2f0, "<f", limit)
            self.step()

    def test_dazing_the_mongoose(self):
        self.finish_level("SSH102b")
        self.step(5)
        hide, daze = "STA_Phase01_A_HideOut", "STA_Phase01_C_VaporTrouble"
        self.mongoose(hide, daze, daze, hide, daze)                    # twice: once took two looks
        self.assertEqual(self.stat("mongoose_dazed_max"), 2)
        self.die()
        self.g.state(self.g.mind, "STA_init")
        self.retry()
        self.mongoose(hide, daze, hide)                                # a new fight counts from nothing
        self.assertEqual(self.stat("mongoose_dazed_max"), 2)
        self.mongoose("STA_Phase02_E_Vapor", hide, daze)
        self.assertEqual(self.stat("mongoose_dazed_max"), 3)

    def test_keep_your_cool(self):
        self.finish_level("SSH102b")
        self.step(5)
        self.steamed()                                                 # not in the fight yet
        self.mongoose("STA_Phase01_A_HideOut", "STA_Phase03_B_FreeFight")
        self.steamed()
        self.assertTrue(self.e.run["steamed"])
        self.die()
        self.g.state(self.g.mind, "STA_init")
        self.retry()
        self.mongoose("STA_Phase01_A_HideOut", "STA_Phase03_B_FreeFight")
        self.assertEqual(self.stat("mongoose_no_steam"), 0)
        self.finish_level("Bateau01")
        self.assertEqual(self.stat("mongoose_no_steam"), 1)

    def test_the_next_levels_body_comes_before_the_level(self):
        self.finish_level("SSH102b")
        self.step(5)
        self.mongoose("STA_Phase01_A_HideOut", "STA_Phase01_C_VaporTrouble")
        self.e.run["attempt_heals"] = 9
        top = self.e._top
        self.e._top = lambda a: "bateau01" if a == self.g.player else top(a)
        self.e._player = None
        self.e._look_at_player(self.g.player, self.t)
        self.e._top = top
        self.assertEqual((self.e.run["fight"], self.e.run["attempt_heals"]), (True, 9))
        self.assertTrue(self.e._dazed)                                 # the same puff of steam isn't a second one
        self.step()
        self.assertEqual(self.stat("mongoose_dazed_max"), 1)
        self.finish_level("Bateau01")
        self.assertEqual((self.stat("mongoose_no_steam"), self.stat("mongoose_few_heals")), (1, 0))

    def test_keep_your_cool_needs_the_whole_fight(self):
        self.g.state(self.g.mind, "STA_Phase03_B_FreeFight")           # the app started in the middle of it
        self.finish_level("SSH102b")
        self.step(5)
        self.finish_level("Bateau01")
        self.assertEqual(self.stat("mongoose_no_steam"), 0)

    def test_steamed_and_beaten(self):
        self.finish_level("SSH102b")
        self.step(5)
        self.mongoose("STA_Phase01_A_HideOut")
        self.steamed()
        self.finish_level("Bateau01")
        self.assertEqual(self.stat("mongoose_no_steam"), 0)

    def test_five_pills_from_a_checkpoint(self):
        self.finish_level("SSH102b")
        self.g.w(self.g.player + 0xb0, "<3f", 5000.0, 0.0, 0.0)
        self.e._player, self.e.run["whole"] = None, None
        self.step(5)
        self.assertIs(self.e.run["whole"], False)
        self.finish_level("Bateau01")
        self.assertEqual(self.stat("mongoose_few_heals"), 1)

    def test_a_player_left_over_from_another_map(self):
        self.step(2)
        mine = self.e._alive
        self.assertEqual(mine, self.g.player)
        top = self.e._top
        self.e._top = lambda a: "banque01" if a == self.g.soldiers[0] else top(a)
        self.e._look_at_player(self.g.soldiers[0], self.t)             # alive, but somewhere else
        self.assertEqual(self.e._alive, mine)

if __name__ == "__main__":
    unittest.main()
