# SPDX-License-Identifier: GPL-3.0-or-later
"""TrackMania Nations Forever: the replay reader (tm_gbx.py), the campaign counts (trackmania.py) and the set."""
import struct
import tempfile
import os
import unittest
from pathlib import Path

from prism.readers import tm_gbx
from prism.readers import trackmania
from prism.core import tracker

TRACK = {t["code"]: t for t in trackmania.CAMPAIGN}
NATIONS = [Path(p) / "GameData" / "Tracks" / "Campaigns" / "Nations"
           for p in (os.environ.get("TM_INSTALL", "-"),          # or point it at a copy of the game
                     "D:/SteamLibrary/steamapps/common/TrackMania Nations Forever",
                     "C:/Program Files (x86)/Steam/steamapps/common/TrackMania Nations Forever")]


def run(code, ms, **kw):
    r = {"uid": TRACK[code]["uid"], "best": ms, "respawns": 0, "valid": True, "login": "me", "inputs": True,
         "consistent": True, "gas_full": False, "braked": True, "steered_left": True, "longest_air": 0.0,
         "air_total": 0.0, "top_kmh": 300.0}
    r.update(kw)
    return r


class Folder(unittest.TestCase):
    """trackmania.flat over a fake Documents/TrackMania folder, replays stubbed by name."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "Profiles").mkdir()
        (self.dir / "Profiles" / "me.Profile.Gbx").write_bytes(b"GBX\x06\x00BUCR\x02\x00\x00\x00me")
        self.auto = self.dir / "Tracks" / "Replays" / "Autosaves"
        self.auto.mkdir(parents=True)
        self.runs = {}
        self._read = trackmania._read
        trackmania._read = lambda p: self.runs.get(p.name)

    def tearDown(self):
        trackmania._read = self._read

    def add(self, name, r):
        (self.auto / name).write_bytes(b"GBX")
        self.runs[name] = r

    def test_medals_count_from_the_track_files(self):
        self.add("me_A01.Replay.Gbx", run("A01", TRACK["A01"]["gold"]))          # exactly gold counts
        self.add("me_A02.Replay.Gbx", run("A02", TRACK["A02"]["gold"] + 1))      # 1 ms over: silver
        v = trackmania.flat(self.dir)
        self.assertEqual((v["finished_white"], v["gold_white"], v["silver_all"]), (2, 1, 2))

    def test_someone_elses_replay_never_counts(self):
        self.add("friend_A01.Replay.Gbx", run("A01", 20000, login="friend"))
        self.add("me_A02.Replay.Gbx", run("A02", 20000, valid=False))            # the game says not valid
        self.add("me_A03.Replay.Gbx", run("A03", 20000, consistent=False))       # header edited by hand
        v = trackmania.flat(self.dir)
        self.assertEqual((v["finished_all"], v["replays_rejected"]), (0, 3))

    def test_a_profile_file_has_to_be_real(self):
        """Their replay plus an empty file named after their login: still not counted."""
        (self.dir / "Profiles" / "speedking.Profile.Gbx").write_bytes(b"")
        (self.dir / "Profiles" / "fastone.Profile.Gbx").write_bytes(b"GBX\x06\x00BUCR\x02\x00\x00\x00me")   # my profile, renamed
        self.assertEqual(trackmania.profiles(self.dir), {"me"})
        self.add("speedking_A01.Replay.Gbx", run("A01", 20000, login="speedking"))
        self.add("fastone_A02.Replay.Gbx", run("A02", 20000, login="fastone"))
        self.assertEqual(trackmania.flat(self.dir)["finished_all"], 0)

    def test_a_live_run_fits_in_the_time_the_game_ran(self):
        """Seen live, a 50-second run can't appear 10 seconds after the game started: copied in, not driven."""
        self.add("me_A01.Replay.Gbx", run("A01", 50000))
        os.utime(self.auto / "me_A01.Replay.Gbx", (2_000_010, 2_000_010))
        self.add("me_A02.Replay.Gbx", run("A02", 30000))
        os.utime(self.auto / "me_A02.Replay.Gbx", (2_000_040, 2_000_040))
        v = trackmania.flat(self.dir, since=2_000_000)
        self.assertEqual((v["finished_all"], v["replays_rejected"]), (1, 1))
        self.assertEqual(trackmania.flat(self.dir)["finished_all"], 2)          # all replays (imported) still count

    def test_a_saved_run_counts_alongside_the_best_one(self):
        self.add("me_D12.Replay.Gbx", run("D12", 42000, gas_full=False))
        self.add("me_D12_flat_out.Replay.Gbx", run("D12", 60000, gas_full=True))  # slower, but full gas
        v = trackmania.flat(self.dir)
        self.assertEqual((v["d12_full_gas"], v["finished_red"]), (1, 1))

    def test_restrictions_need_their_medal(self):
        self.add("me_D14a.Replay.Gbx", run("D14", TRACK["D14"]["gold"] + 1, braked=False))   # no brakes but too slow
        self.add("me_A12a.Replay.Gbx", run("A12", TRACK["A12"]["gold"], steered_left=False))
        v = trackmania.flat(self.dir)
        self.assertEqual((v["d14_nobrake_gold"], v["a12_noleft_gold"]), (0, 1))

    def test_purist_needs_gold_and_clean_in_the_same_run(self):
        self.add("me_A01a.Replay.Gbx", run("A01", TRACK["A01"]["gold"], respawns=1))
        self.add("me_A01b.Replay.Gbx", run("A01", TRACK["A01"]["bronze"], respawns=0))
        v = trackmania.flat(self.dir)
        self.assertEqual((v["purist_white"], v["clean_all"], v["gold_white"]), (0, 1, 1))

    def test_so_close_is_just_behind_the_author_time(self):
        self.add("me_A01.Replay.Gbx", run("A01", TRACK["A01"]["author"] + 70))
        self.add("me_A02.Replay.Gbx", run("A02", TRACK["A02"]["author"]))        # beating it isn't "so close"
        self.assertEqual(trackmania.flat(self.dir)["so_close"], 1)

    def test_the_set_unlocks_from_the_counts(self):
        self.add("me_A01.Replay.Gbx", run("A01", 25590, longest_air=3.2, top_kmh=456.2))
        self.add("me_A04.Replay.Gbx", run("A04", 5990))
        g = tracker.load_game("trackmania")
        saves = tracker.read_save_sources(g, self.dir)
        st = tracker.State(g, saves, {}, None)
        st.unlocked = set()
        got = {a["id"] for a in g["achievements"] if tracker.evaluate(a["condition"], st)}
        self.assertEqual(got, {"green_flag", "hang_time", "blink", "so_close"})     # 5.99 is 0.04 off A04's author time

    def test_since_counts_only_replays_written_after(self):
        self.add("me_A01.Replay.Gbx", run("A01", TRACK["A01"]["gold"]))
        old = self.auto / "me_A01.Replay.Gbx"
        os.utime(old, (1_000_000, 1_000_000))                                     # driven long ago
        self.add("me_A02.Replay.Gbx", run("A02", TRACK["A02"]["gold"]))
        v = trackmania.flat(self.dir, since=2_000_000)
        self.assertEqual((v["finished_all"], v["gold_white"]), (1, 1))
        self.assertEqual(trackmania.flat(self.dir)["finished_all"], 2)

    def test_an_imported_medal_turns_verified_when_driven_again(self):
        """A best time never goes back to "not met": only a run driven while tracking re-earns it."""
        g = tracker.load_game("trackmania")
        ach = next(a for a in g["achievements"] if a["id"] == "green_flag")
        self.add("me_A01.Replay.Gbx", run("A01", 25590))
        os.utime(self.auto / "me_A01.Replay.Gbx", (1_000_000, 1_000_000))       # before the app watched
        tracker._LIVE_SINCE[g["id"]] = 2_000_000
        self.addCleanup(tracker._LIVE_SINCE.pop, g["id"], None)

        def state():
            st = tracker.State(g, tracker.read_save_sources(g, self.dir), {}, None)
            st.unlocked, st.counters = set(), {}
            return st
        unlocks = {"green_flag": {"casual": True}}
        self.assertTrue(tracker.evaluate(ach["condition"], state()))              # met, from the old replay
        self.assertFalse(tracker.redone_live(ach, g, state(), unlocks))           # but not seen live
        self.add("me_A01_again.Replay.Gbx", run("A01", 26000))                    # finished again, now
        os.utime(self.auto / "me_A01_again.Replay.Gbx", (3_000_000, 3_000_000))
        self.assertTrue(tracker.redone_live(ach, g, state(), unlocks))

    def test_signature_sees_a_rewritten_replay(self):
        self.add("me_A01.Replay.Gbx", run("A01", 30000))
        before = trackmania.signature(self.dir)
        (self.auto / "me_A01.Replay.Gbx").write_bytes(b"GBX, a faster run")
        self.assertNotEqual(before, trackmania.signature(self.dir))


class Reader(unittest.TestCase):
    def test_lzo_literals(self):
        # A stream that is one literal run then the end marker.
        self.assertEqual(tm_gbx.lzo1x_decompress(bytes([17 + 5]) + b"hello" + b"\x11\x00\x00", 5), b"hello")

    def test_header_and_login(self):
        xml = (b'<header type="replay" version="TMr.7" exever="2.11.26"><challenge uid="X"/>'
               b'<times best="25590" respawns="2" stuntscore="30" validable="1"/></header>')
        # A made-up login and a documentation-only address: a real replay holds the player's login and LAN IP.
        data = b"GBX\x06\x00BUCR" + b"\x08\x00\x00\x00player01\x1a\x00\x00\x00player01/198.51.100.1:2350\xae\x00\x00\x00" + xml
        h = tm_gbx.header(data)
        self.assertEqual((h["uid"], h["best"], h["respawns"], h["valid"], h["login"]), ("X", 25590, 2, True, "player01"))

    def test_wheels_and_speed(self):
        s = bytearray(61)
        struct.pack_into("<h", s, 18, 4336)
        self.assertAlmostEqual(tm_gbx.speed_kmh(bytes(s)), 275.0, delta=0.1)
        self.assertTrue(tm_gbx.in_air(bytes(s)))
        s[59] |= 1 << 3                                  # one wheel touching
        self.assertFalse(tm_gbx.in_air(bytes(s)))


class Inputs(unittest.TestCase):
    """Keyboard and gamepad, for the input challenges (full gas, no brake, no left)."""
    S = tm_gbx.RACE_START
    neg = staticmethod(lambda x: x & 0xFFFFFFFF)          # how a negative axis value is stored

    def judge(self, events):
        return dict(zip(("gas", "let_go", "braked", "left"), tm_gbx.judge_inputs(events)))

    def test_keyboard(self):
        r = self.judge([(self.S - 10, "Accelerate", 1), (self.S + 500, "SteerRight", 1), (self.S + 900, "SteerRight", 0)])
        self.assertEqual(r, {"gas": True, "let_go": False, "braked": False, "left": False})
        r = self.judge([(self.S, "Accelerate", 1), (self.S + 100, "Brake", 1), (self.S + 200, "SteerLeft", 1)])
        self.assertTrue(r["braked"] and r["left"])

    def test_gamepad_axes(self):
        full = 65536
        r = self.judge([(self.S, "Gas", full), (self.S + 100, "Steer", 20000)])
        self.assertEqual(r, {"gas": True, "let_go": False, "braked": False, "left": False})
        r = self.judge([(self.S, "Gas", full), (self.S + 100, "Gas", self.neg(-30000))])   # one axis: below 0 brakes
        self.assertTrue(r["braked"] and r["let_go"])
        r = self.judge([(self.S, "Gas", full), (self.S + 100, "Steer", self.neg(-500))])   # a nudge left counts
        self.assertTrue(r["left"])

    def test_before_the_start_doesnt_count(self):
        r = self.judge([(self.S - 500, "Brake", 1), (self.S - 400, "SteerLeft", 1), (self.S - 300, "SteerLeft", 0),
                        (self.S - 200, "Accelerate", 1)])
        self.assertEqual(r, {"gas": True, "let_go": False, "braked": False, "left": False})


@unittest.skipUnless(any(p.is_dir() for p in NATIONS), "TrackMania Nations Forever isn't installed here")
class AuthorReplays(unittest.TestCase):
    """The 65 author replays that ship with the game: each one reads, matches its track, and is not ours."""

    def test_all_65(self):
        root = next(p for p in NATIONS if p.is_dir())
        seen = set()
        for p in root.glob("*/*.Replay.[gG]bx"):
            r = tm_gbx.read_replay(p)
            t = trackmania.BY_UID[r["uid"]]
            self.assertEqual(r["best"], t["author"], p.name)
            self.assertFalse(trackmania.counted(r, {"me"}))
            seen.add(t["code"])
        self.assertEqual(len(seen), 65)


if __name__ == "__main__":
    unittest.main()
