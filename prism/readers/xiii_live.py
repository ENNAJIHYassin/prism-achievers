# SPDX-License-Identifier: GPL-3.0-or-later
"""Live XIII - Classic (2003): kills, knockouts, deaths, damage, pickups and difficulty, read by name
from the running game (unreal_objects.py: Core.dll's object list, every property found by its name).

Everything comes from what the game itself keeps on each character and item:
    Pawn.Health / PawnKiller / HitDamageType / LastBoneHit   who killed whom, with what, where hit
    Pawn.Weapon, Actor.Inventory (a chain), Inventory.Charge  what the player holds and carries
    Controller.Enemy                                          a guard that has spotted the player
    GameInfo.Difficulty                                       0 Arcade, 1 Normal, 2 Realistic, 3 XXX
    XIIIPlayerController.bHooked, Hook.HookPoint, Actor.Physics   grappling hook swings
Bodies only stay a moment, so a background thread looks several times a second; the tracker reads
the totals (read()) on its own beat.

Stats (all for this game session; the set's counters add sessions up where it needs a total):
    difficulty, kills, headshots_level_max, fist_ko_streak_max, unseen_streak_max, unseen_stabs,
    clean_kill_streak_max, medkits_found, cowboy_max, last_bullet_kills, sniper_streak_max,
    grenade_multi_max, rocket_multi_max, doors_unlocked, armour_found, full_armour, hook_chain_max,
    improvised_kos, drowned, untouched_levels, pacifist_levels, documents_found, skills_learned,
    finish_him, last_word, unseen_levels; "docs:<map>": documents picked up there (most in one attempt),
    jump_kos, fbi_projector, fbi_gadgets, mongoose_dazed_max, mongoose_no_steam,
    spring_break (every prop in the beach house broken), punching_bag (the FBI gym's bag knocked down),
    deaths, credits (the ending credits reached from the last level), level (the map being played now)
Levels finished, by map name (read() with "done:<map>" / "secs:<map>"): a level counts as finished when the
game goes straight from it to the level that follows; secs is how long it took by the game's own clock, from the
level's start (deaths and checkpoints included). A level loaded from a checkpoint inside it is finished, but not
timed, and not "untouched", "unseen" or the like.
"""
from __future__ import annotations

import json
import math
import struct
import threading
import time
from pathlib import Path

from prism.readers import unreal_objects

PROPS = {
    "health": ("Pawn", "Health"), "killer": ("Pawn", "PawnKiller"), "hit_type": ("Pawn", "HitDamageType"),
    "bone": ("Pawn", "LastBoneHit"), "weapon": ("Pawn", "Weapon"), "controller": ("Pawn", "Controller"),
    "inventory": ("Actor", "Inventory"), "physics": ("Actor", "Physics"), "charge": ("Inventory", "Charge"),
    "enemy": ("Controller", "Enemy"), "difficulty": ("GameInfo", "Difficulty"),
    "reload": ("Weapon", "ReloadCount"), "hooked": ("XIIIPlayerController", "bHooked"),
    "hook_point": ("Hook", "HookPoint"),
    "ammo_type": ("Weapon", "AmmoType"), "ammo_amount": ("Ammunition", "AmmoAmount"),
    "alt_fire": ("Controller", "bAltFire"),
    "static_mesh": ("Actor", "StaticMesh"), "broken_mesh": ("BreakableMover", "BreakedStaticMesh"),
    "holding": ("Pawn", "bPrisonner"),
    "gunship_health": ("HelicoDeco", "Health"),
    "speed_limit": ("Pawn", "SpeedFactorLimit"), "key_num": ("Mover", "KeyNum"),
    "location": ("Actor", "Location"), "clock": ("LevelInfo", "TimeSeconds"),
    # Cheats only work in a level that allows them, and none of the game's do. (Not Controller.bGodMode: the game
    # turns that on by itself, in a level's opening flash, on the cable car and behind a mounted gun.)
    "cheats": ("LevelInfo", "bAllowCheat"), "flying": ("PlayerController", "bCheatFlying"),
}
NEEDED = ("health", "killer", "hit_type", "bone", "weapon", "inventory", "charge")
OFFSET_AT = 0x34        # UProperty.Offset in this build
STATE_AT, NODE_AT = 0x0C, 0x1C      # UObject.StateFrame, and in it the state the object is in
MASK_AT = 0x64          # UBoolProperty: which bit of the word is this one
SUPER_AT = 0x28         # UStruct.SuperField (parent class)
TICK = 0.15
QUICK = 0.02             # while the revolver's alternate fire is held: it shoots every 0.15 s
RESCAN = 1.0
RELEARN = 3.0
MULTI_WINDOW = 1.0      # kills this close together count as "at once" (one grenade, one rocket)
AT_START = 800.0         # this close to the level's PlayerStart: the level begins, not a checkpoint inside it
SETTLE = 4.0            # a level's opening seconds: the scripts set health, give items
STUNS = {"DTStunned", "DTSureStunned", "DTDropAfterStun"}
HARMLESS = STUNS | {"DTFisted"}             # knocked out, not killed (the game sets their health to nothing all the same)
KNIFED = {"DTH2HBlade", "DTBladeCut", "DTHeadShot"}   # stabbed, hit by a thrown knife, or either one in the head
ARMS_LENGTH = 140.0                         # closer than this it was in the hand
HEAD_BONES = {"X Head"}
MEDKITS = ("medkit", "fullmedkit")          # class names compared in lower case
ARMOUR = ("casque", "casquemk2", "giletmk1", "giletmk2")
PHYS_WALKING = 1
APART = 100.0            # two hooks closer than this are the same one

STATS = ("difficulty", "kills", "headshots_level_max", "fist_ko_streak_max", "unseen_streak_max", "unseen_stabs",
         "clean_kill_streak_max", "medkits_found", "cowboy_max", "last_bullet_kills", "sniper_streak_max",
         "grenade_multi_max", "rocket_multi_max", "doors_unlocked", "armour_found", "full_armour", "hook_chain_max",
         "improvised_kos", "drowned", "untouched_levels", "pacifist_levels", "documents_found",
         "skills_learned", "finish_him", "last_word", "unseen_levels", "spring_break",
         "punching_bag", "deaths", "credits",
         # Challenges (Realistic or XXX where it says so)
         "clean_level_streak_max",   # levels finished in a row without dying
         "by_a_thread",              # a level finished with 5 health or less
         "uninvited_guest",          # the Clan of Twenty's meeting place reached unseen (Sanctuary)
         "unarmed_asylum",           # Plain Rock's high-security block escaped with fists and furniture
         "hook_kills",               # kills while hanging from the grappling hook
         "zipline_kills",            # kills while sliding down a zip line
         "silent_camp",              # the SPADS camp's beige tent cleared unseen
         "crossbow_headshots",       # different enemies killed with a crossbow bolt to the head, this playthrough
         "counter_sniper",           # an enemy sniper killed with your own sniper rifle
         # What most people walk past
         "helicopter_down",          # the gunship at Brighton Beach shot down
         "ducks_shot",               # ducks brought down at Kellownee Lake
         "shark_close",              # swum right up to one of the sharks off the SPADS island
         "arms_cache",               # stood on the container with the hidden weapons in the submarine pen
         "cue_ball_kos",             # someone knocked out with a billiard ball
         "hostage_kills",            # kills with a hostage held in front
         "improvised_kinds",         # different kinds of objects someone was taken down with, ever
         "guns_used",                # different weapons someone was killed with, ever
         "far_knife",                # the furthest kill with a thrown knife, in metres
         "no_heal_streak_max",       # levels finished in a row on Realistic or XXX without healing
         "mongoose_few_heals",       # the Mongoose's level finished healing at most MONGOOSE_HEALS times in one attempt
         "jump_kos",                 # someone knocked out by landing on his head
         "fbi_projector",            # the projector in the FBI's briefing room turned on
         "fbi_gadgets",              # different computers and machines used at FBI headquarters
         "mongoose_dazed_max",       # times the Mongoose was dazed by the missiles' steam in one attempt
         "mongoose_no_steam")        # the Mongoose beaten without XIII getting caught in it himself, in one attempt
COLLECTIONS = {"crossbow": "crossbow_headshots", "objects": "improvised_kinds", "guns": "guns_used"}
CASUAL = "_casual"
ASYLUM, CLAN_MEETING, SPADS_CAMP = "prock01a", "sanc02a", "spads02a"
MONGOOSE = "ssh102b"             # the last level: the fight with the Mongoose (his death is scripted, not a kill)
FULL_HEALTH = 150                # on every difficulty; the game shows it as 100
MONGOOSE_MIND = "MangousteSSH1Controller"
FIGHT_AHEAD = {"STA_init", "STA_Phase00"}     # what he's doing before the fight; "STA_Phase01_..." to 03 during it
STEAMED = 0.75                   # steam halves how fast XIII can walk; nothing else touches that limit
MONGOOSE_HEALS = 5               # medkits used in the attempt that beats him, counted from the last death or load
FIRST_LEVEL = "plage00"          # a new game starts here: a new playthrough
BROKEN = 1.5                     # an object breaks or leaves the hand as it hits: it still did it this much later
# Every kind of object that can be picked up and used on somebody, whichever class it is.
OBJECTS = {"decochair": "chair", "decobarsit": "stool", "decoashtray": "ashtray", "decobottle": "bottle",
           "decobottletwo": "bottle", "decobottlethree": "bottle", "decobrik": "brick", "decobroom": "broom",
           "decobroomprock": "broom", "decocue": "cue", "decowball": "ball", "decoshovelsand": "shovel",
           "decoshovelsnow": "shovel", "decoglassshard": "glass", "decophone": "phone", "decodart": "dart"}
GUNS = {"beretta": "9mm", "magnum": "revolver", "miniuzi": "minigun", "fusilpompe": "shotgun", "fusilchasse": "hunting gun",
        "m16": "assault rifle", "kalash": "kalash", "m60": "m60", "fusilsnipe": "sniper rifle", "arbalete": "crossbow",
        "arbaletex3": "triple crossbow", "lharpon": "harpoon", "bazook": "bazooka", "tknife": "knife",
        "grenad": "grenade", "fgrenad": "grenade", "grenadb": "grenade", "fgrenadb": "grenade"}
SHARKS, PEN = "spads01", "base01"
LOCKED = {"Locked", "UnLocking"}
DOOR_REACH = 300.0
SHARK_REACH = 350.0
CACHE, CACHE_REACH = (-6180.0, -3210.0, 1100.0), (330.0, 120.0)     # across, up and down
METRE = 85.0                     # Unreal units: XIII is 150 of them tall
IMPROVISED = ("fists",)        # plus any "deco..." object
REALISTIC = 2                    # Realistic or harder (XXX is 3)
BEACH_HOUSE = "plage01"          # the beach house: its breakable props (BreakableMover)
GYM = "amos01"                   # FBI headquarters: the punching bag (mesh "AMsacsable...")
DOCUMENTS = ("xiiidocuments",)
SKILLS = ("breathskill", "sniperskill", "stunningskill", "sixsenseskill", "dualweaponskill", "firstaidskill",
          "silentwalkskill", "picklockskill")
PROJECTOR = "xiiimover11"         # FBI headquarters' machines, by their names in the map
GADGETS = {PROJECTOR, "xiiimover8", "xiiimovervartime1", "xiiimovervartime2", "xiiimovervartime3", "xiiimovervartime5"}
ON_HEAD, HEAD_WIDE = 75.0, 120.0     # XIII this far above him and no further to the side, ...
FALLING = 10.0                       # ... and this much lower than a look ago: he landed on him
MELEE = {"DTFisted", "DTStunned", "DTSureStunned", "DTH2HBlade", "DTCouDCross"}
FULL_CYLINDER = 6
REVOLVER_DAMAGE = 60     # a round takes 100 off a man, less from an arm or a leg
HIT_SHOWS = 0.1          # (the next round leaves 0.15 s after it)
LANDED = 0.3             # by then the last shot has hit someone or missed
CREDITS = "mapcredits"
MENU = "mapmenu"
# The campaign in order, as each map names the next one (MapInfo.NextMapLevelWithUnr).
CAMPAIGN = ("plage00", "plage01", "banque01", "amos01", "toits01", "hual01a", "hual01b", "hual02", "hual04a", "hual04c",
            "kello01a", "kello01b", "prock01a", "prock03", "prock04a", "prock04b", "spads01", "spads02a", "spads02b",
            "base01", "smarin01", "smarin02", "usa01", "usa02", "palace01", "sanc01", "sanc02a", "sanc02b", "sanc03",
            "ssh101a", "ssh101b", "ssh101c", "ssh102b", "bateau01", CREDITS)
LEVELS = set(CAMPAIGN) - {CREDITS}
NEXT = dict(zip(CAMPAIGN, CAMPAIGN[1:]))
NOT_LEVELS = {MENU, CREDITS}
# Nobody to fight: the opening on the beach and the boat at the end. Finishing these
# unhurt, unseen or without killing says nothing.
NO_ENEMIES = {"plage00", "bateau01"}


class Engine:
    def __init__(self, proc, start_thread: bool = True, store: Path | None = None, fair: bool = True,
                 cheats: list[str] | tuple = ()):
        """store: a small file for what lasts a whole playthrough (unique enemies), across game sessions.
        fair: not in Casual mode (set_fair changes it later). cheats: seen earlier in this run of the game."""
        self.proc = proc
        self.store = store
        self._fair = fair
        self._cheats: list[str] = list(cheats)     # seen in this run of the game
        self.playthrough = self._load_playthrough()
        self.stats = {k: 0 for k in STATS}
        self._count_collections()
        self.events: list[dict] = []          # recent, for debugging (kept short)
        self.errors: list[str] = []           # each different error once (the tracker prints them to app.log)
        self.done: dict[str, int] = {}        # maps finished this session
        # Documents picked up, by map: the most in one attempt (a reload after dying gives the same ones back).
        # The original's only collectible documents: 7 XIIIDocuments pickups (Amos01, Kello01b, PRock03,
        # SPADS02a, Bateau01, and two carried by guests in Palace01). The dossier menu's 12 files, skill pages
        # and chapter documents unlock by progress (NbMap), not by collecting.
        self.docs: dict[str, int] = {}
        self._docs_attempt = 0
        self.secs: dict[str, float] = {}      # map -> seconds the finishing life took
        self._start = None                    # where the level begins, and the object with its clock
        self._clock_of = None
        self._lock = threading.Lock()
        self.objs = unreal_objects.Objects(proc)
        self.ok = self.objs.ok
        self.error = self.objs.error
        if not self.ok:
            return
        self._learned = 0.0
        try:
            self._learn()
        except (OSError, struct.error, KeyError) as e:
            self.ok, self.error = False, str(e)
            return
        self._reset_run(None)
        self._pawns: list[int] = []
        self._dead: set[int] = set()
        self._stunned: set[int] = set()
        self._alerted: set[int] = set()
        self._last_scan = 0.0
        self._inv: dict[str, int] | None = None
        self._player = self._alive = None
        self._health = None
        self._recent = {"DTGrenaded": [], "DTRocketed": []}
        self._fist_streak = self._unseen_streak = self._clean_streak = self._sniper_streak = 0
        self._cowboy, self._magnum_reload = 0, None
        self._hook_chain, self._last_hook = 0, None
        self._pieces: dict[int, int] = {}       # enemies' armour: how many pieces each wears
        self._stripped: set[int] = set()        # ... and who lost one
        self._hp: dict[int, int] = {}           # enemies' health last time (for hits)
        self._armed: dict[int, str] = {}        # what they hold (dropped the moment they die)
        self._object = ("", 0.0)                # the last object in XIII's hand (chair, bottle...), and when
        self._scene: dict[str, list[int]] = {}  # this level's doors, sharks, gunship
        self._doors: dict[int, str] = {}        # each door's state last time
        self._gunship: dict[int, int] = {}
        self._used: set[str] = set()            # the FBI's machines used so far
        self._dazed = False                     # the Mongoose, last time
        self._path: list[tuple] = []            # where XIII was in the last two looks
        self._who: dict[int, str] = {}          # each enemy's own name, taken while it's alive
        self._fanning = False                   # the revolver's alternate fire held down: look more often
        self._burst = None                      # revolver alt-fire run: [shots, hits, clean]
        self._no_heals = 0                      # ... and without healing
        self._clean_levels = 0                  # levels finished in a row without dying (Realistic+)
        self._stop = threading.Event()
        if start_thread:
            threading.Thread(target=self._loop, daemon=True, name="xiii-live").start()

    # -- the playthrough (kept in a file) ---------------------------------------------------------
    def _load_playthrough(self) -> dict:
        try:
            data = json.loads(self.store.read_text(encoding="utf-8")) if self.store else {}
        except (OSError, ValueError):
            data = {}
        return {k: set(data.get(k, [])) for what in COLLECTIONS for k in (what, what + CASUAL)}

    def _save_playthrough(self):
        if not self.store:
            return
        try:
            tmp = self.store.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: sorted(v) for k, v in self.playthrough.items()}), encoding="utf-8")
            tmp.replace(self.store)
        except OSError:
            pass

    def _new_playthrough(self):
        for k in ("crossbow", "crossbow" + CASUAL):  # the other collections are for good
            self.playthrough[k] = set()
        self._count_collections()
        self._save_playthrough()

    def _count_collections(self):
        """What was collected in Casual mode or with cheats only counts there."""
        casual = bool(self._cheats) or not self._fair
        for what, stat in COLLECTIONS.items():
            self.stats[stat] = len(self.playthrough[what] | (self.playthrough[what + CASUAL] if casual else set()))

    def set_fair(self, fair: bool):
        if fair != self._fair:
            with self._lock:
                self._fair = fair
                self._count_collections()

    # -- setup -----------------------------------------------------------------------------------
    def _learn(self):
        """Classes and where their properties are. The game only loads what a level needs, so this is done again
        whenever classes turn up that weren't there before (attached at the menu, there isn't even a door)."""
        rows = self.objs.describe(self.objs.headers())
        names = {a: n for a, n, c, o in rows if c == "Class"}
        off, mask = {}, {}
        for a, n, c, o in rows:
            if c.endswith("Property"):
                for k, (cls, prop) in PROPS.items():
                    if o == cls and n == prop:
                        off[k] = self.objs.u32(a + OFFSET_AT)
                        if c == "BoolProperty":
                            mask[k] = self.objs.u32(a + MASK_AT)
        missing = [k for k in NEEDED if k not in off]
        if missing:
            raise KeyError(f"properties not found: {missing}")
        self.class_name, self.off, self.mask = names, off, mask
        self.pawn_classes = {a for a in names if self._is_a(a, "Pawn")}
        # The menu and credits maps may run a plain GameInfo or another subclass: any of them names the map.
        self.game_classes = {a for a in names if self._is_a(a, "GameInfo")}

    def _learn_more(self, heads, now):
        cls_at = self.objs.layout["obj_class"]
        seen = {int.from_bytes(h[cls_at:cls_at + 4], "little") for h in heads.values()}
        if seen - {0} <= self.class_name.keys() or now - self._learned < RELEARN:
            return
        self._learned = now
        try:
            self._learn()
        except (OSError, struct.error, KeyError):
            pass                             # in the middle of loading: what was known stays, next time again

    def _is_a(self, cls: int, base: str) -> bool:
        for _ in range(32):
            if not cls:
                return False
            if self.class_name.get(cls) == base:
                return True
            try:
                cls = self.objs.u32(cls + SUPER_AT)
            except OSError:
                return False
        return False

    # -- small readers ---------------------------------------------------------------------------
    def _u32(self, a):
        return self.objs.u32(a)

    def _i32(self, a):
        return struct.unpack("<i", self.proc.read(a, 4))[0]

    def _cls(self, obj) -> str:
        if not obj:
            return ""
        c = self._u32(obj + self.objs.layout["obj_class"])
        return self.class_name.get(c) or self.objs.name(self._u32(c + self.objs.layout["obj_name"]))

    def _name(self, obj) -> str:
        return self.objs.name(self._u32(obj + self.objs.layout["obj_name"])).lower()

    def _top(self, obj) -> str:
        """The package an object lives in: for actors, the map's name."""
        o = self.objs.layout.get("obj_outer")
        if o is None:
            return ""
        for _ in range(16):
            outer = self._u32(obj + o)
            if not outer:
                return self.objs.name(self._u32(obj + self.objs.layout["obj_name"])).lower()
            obj = outer
        return ""

    def _state(self, obj) -> str:
        """The script state an object is in ("Locked", "Dying")."""
        frame = self._u32(obj + STATE_AT)
        node = self._u32(frame + NODE_AT) if frame else 0
        return self.objs.name(self._u32(node + self.objs.layout["obj_name"])) if node else ""

    def _at(self, obj) -> tuple[float, float, float]:
        return struct.unpack("<3f", self.proc.read(obj + self.off["location"], 12))

    # -- the loop --------------------------------------------------------------------------------
    def _loop(self):
        while not self._stop.is_set():
            t = time.monotonic()
            try:
                self.step(t)
            except (OSError, struct.error):
                pass                       # the game moved memory around (a level loading): next tick
            except Exception as e:         # never take the tracker down, but say what went wrong, once
                self._report(e)
            self._stop.wait(max(0.0, (QUICK if self._fanning else TICK) - (time.monotonic() - t)))

    def _report(self, e: Exception):
        import traceback
        tb = traceback.extract_tb(e.__traceback__)
        where = f" at {tb[-1].filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]} line {tb[-1].lineno} ({tb[-1].name})" if tb else ""
        msg = f"{type(e).__name__}{where}: {e}"
        if msg not in self.errors and len(self.errors) < 20:
            self.errors.append(msg)

    def stop(self):
        if hasattr(self, "_stop"):
            self._stop.set()

    def read(self, spec: dict):
        if not self.ok:
            return None
        with self._lock:
            stat = spec["stat"]
            if stat == "level":                      # the map being played now
                return self.run.get("level") or None
            if stat.startswith("done:"):
                return self.done.get(stat[5:], 0)
            if stat.startswith("secs:"):
                return self.secs.get(stat[5:])
            if stat.startswith("docs:"):
                return self.docs.get(stat[5:], 0)
            return self.stats.get(stat)

    def _bump(self, k, n=1):
        self.stats[k] += n

    def _max(self, k, v):
        if v > self.stats[k]:
            self.stats[k] = v

    def _note(self, **kw):
        self.events.append(kw)
        del self.events[:-50]

    # -- levels ----------------------------------------------------------------------------------
    def _reset_run(self, level):
        self._docs_attempt = 0
        self.run = {"level": level, "started": time.monotonic(), "damaged": False, "kills": 0, "headshots": 0,
                    "spotted": False, "deaths": 0, "medkits_used": 0, "hardest": None, "easiest": None,
                    "weapons": set(), "body_shots": 0, "downs": 0, "attempt_heals": 0,
                    "fight": False, "dazed": 0, "steamed": False,       # the Mongoose, in this attempt
                    "whole": None,          # played from the level's start? (None: not known yet)
                    "clock": 0.0,           # the game's own clock when last seen on this map...
                    "before": 0.0}          # ...and what earlier lives took: a checkpoint starts it at 0 again

    def _map(self, games) -> tuple[str, int]:
        """The map being played and its game object: the newest one that names a map. While the next level loads, only the
        engine's own empty map ("entry") is there for a moment: that isn't leaving the level."""
        for game in reversed(games):
            level = self._top(game)
            if level in LEVELS or level in NOT_LEVELS or level.startswith(("dm_", "ctf_", "sb_")):
                return (level if level in LEVELS or level == CREDITS else MENU), game     # multiplayer: not the story
        return "", 0

    def _enter(self, level, now):
        """A new map is being played. Coming straight from the level before it means that one was finished;
        the same map again is a reload after dying (the run goes on); the menu, or a save from anywhere else,
        ends it unfinished."""
        prev = self.run["level"]
        if level == prev:
            return
        finished = NEXT.get(prev) == level and now - self.run["started"] > SETTLE
        if finished:
            self.done[prev] = 1
            if self.run["whole"] is not False and self.run["clock"] > 0:      # no clock, no time
                self.secs[prev] = round(self.run["before"] + self.run["clock"], 1)
            if level == CREDITS:
                self.stats["credits"] = 1
            if prev not in NO_ENEMIES and self.run["whole"] is not False:
                if not self.run["damaged"]:
                    self._bump("untouched_levels")
                if self.run["kills"] == 0:
                    self._bump("pacifist_levels")
                if not self.run["spotted"]:
                    self._bump("unseen_levels")
            if self.run["whole"] is not False:
                self._challenges(self.run)
            else:
                self._clean_levels = self._no_heals = 0      # who knows what happened before the checkpoint
            if prev == MONGOOSE:                             # any difficulty, and from a checkpoint too: one attempt
                if self.run["attempt_heals"] <= MONGOOSE_HEALS:
                    self.stats["mongoose_few_heals"] = 1
                if self.run["fight"] and not self.run["steamed"]:
                    self.stats["mongoose_no_steam"] = 1
        if prev in LEVELS and (not finished or level in NOT_LEVELS):
            self._clean_levels = self._no_heals = 0  # left unfinished, or back to the menu: the run of levels is over
        if level == FIRST_LEVEL and (prev is None or prev in NOT_LEVELS):
            self._new_playthrough()                  # a new game from the menu
        self._reset_run(level)
        self.run["started"] = now
        self._player = None                          # look at XIII afresh: where he starts, what he carries

    def _challenges(self, run):
        """A finished level run. Only runs played wholly on Realistic or XXX count for the Realistic ones."""
        realistic = run["easiest"] is not None and run["easiest"] >= REALISTIC
        self._clean_levels = self._clean_levels + 1 if realistic and run["deaths"] == 0 else 0
        self._max("clean_level_streak_max", self._clean_levels)
        if realistic and run.get("end_health") is not None and run["end_health"] > 0 \
                and run["end_health"] * 100 // FULL_HEALTH <= 5:
            self.stats["by_a_thread"] = 1
        if realistic and run["level"] == CLAN_MEETING and not run["spotted"]:
            self.stats["uninvited_guest"] = 1
        if realistic and run["level"] == ASYLUM and run["downs"] >= 5 and \
                all(w in IMPROVISED or w.startswith("deco") for w in run["weapons"]):
            self.stats["unarmed_asylum"] = 1
        self._no_heals = self._no_heals + 1 if realistic and run["medkits_used"] == 0 and run["downs"] >= 3 else 0
        self._max("no_heal_streak_max", self._no_heals)
        if realistic and run["level"] == SPADS_CAMP and not run["spotted"] and run["downs"] >= 1:
            self.stats["silent_camp"] = 1

    # -- the level's start and its clock -----------------------------------------------------------
    def _level_info(self, heads, level):
        """Where this level begins (its PlayerStart) and the object that keeps its clock."""
        cls_at, self._start, self._clock_of = self.objs.layout["obj_class"], None, None
        if level in NOT_LEVELS:
            return
        for a, h in heads.items():
            kind = self.class_name.get(int.from_bytes(h[cls_at:cls_at + 4], "little"), "")
            if kind == "PlayerStart" and "location" in self.off and self._top(a) == level:
                self._start = self._at(a)
            elif kind == "LevelInfo" and self._top(a) == level:
                if "clock" in self.off:
                    self._clock_of = a
                if self._flag(a, "cheats"):
                    self._cheated("cheats switched on")

    def _new_life(self, player):
        """XIII has a new body: the level begins, or he's back at its start or at a checkpoint. A level started over
        is a new attempt at it; one that was loaded from a checkpoint inside it isn't played from the start."""
        r, at_start = self.run, True
        if self._top(player) != r["level"]:              # the next level's body, before the level itself is noticed
            return
        self._clock_of = None                            # a new map object keeps it now: found at the next scan
        if self._start and "location" in self.off:
            at_start = math.dist(self._at(player), self._start) < AT_START
        if not at_start:
            if r["whole"] is None:
                r["whole"] = False
            r["before"] += r["clock"]
        elif r["whole"] is not None:
            deaths, started = r["deaths"], r["started"]
            self._reset_run(r["level"])
            self.run.update(deaths=deaths, started=started)
        self.run["clock"] = 0.0
        if at_start:
            self.run["whole"] = True

    # -- doors, sharks, the gunship, the hidden weapons ---------------------------------------------
    def _level_scene(self, heads, level):
        wanted = {"Porte": "doors", "LiftDoor": "doors"}
        if level == SHARKS:
            wanted["Shark"] = "sharks"
        elif level == BEACH_HOUSE:
            wanted["HelicoDeco"] = "gunship"
        elif level == GYM:
            wanted.update(XIIIMover="gadgets", XIIIMoverVarTime="gadgets")
        elif level == MONGOOSE:
            wanted[MONGOOSE_MIND] = "mongoose"
        cls_at, scene = self.objs.layout["obj_class"], {k: [] for k in ("doors", "sharks", "gunship", "gadgets", "mongoose")}
        for a, h in heads.items():
            what = wanted.get(self.class_name.get(int.from_bytes(h[cls_at:cls_at + 4], "little"), ""))
            if what and self._top(a) == level:
                if what != "gadgets" or self._name(a) in GADGETS:
                    scene[what].append(a)
        if set(scene["doors"]) != set(self._scene.get("doors", [])):
            self._doors = {}                         # another map, or this one loaded again
        self._scene = scene

    def _look_around(self, player):
        """What's near XIII, or what he did to it."""
        off, level = self.off, self.run["level"]
        if "location" not in off:
            return
        here = self._at(player)
        self._path = [*self._path[-1:], here]
        self._machines()
        self._steam(player)
        for d in self._scene.get("doors", []):
            state = self._state(d)
            was, self._doors[d] = self._doors.get(d), state
            # Picked with a lockpick or opened with its key: a script opening one far away doesn't count.
            if was in LOCKED and state and state not in LOCKED and math.dist(here, self._at(d)) < DOOR_REACH:
                self._bump("doors_unlocked")
        for a in self._scene.get("sharks", []):
            if math.dist(here, self._at(a)) < SHARK_REACH:
                self.stats["shark_close"] = 1
        for a in self._scene.get("gunship", []):
            if "gunship_health" in off:
                hp = self._i32(a + off["gunship_health"])
                if hp <= 0 < self._gunship.get(a, 0):
                    self.stats["helicopter_down"] = 1
                self._gunship[a] = hp
        if level == PEN and "physics" in off and self.proc.read(player + off["physics"], 1)[0] == PHYS_WALKING \
                and math.dist(here[:2], CACHE[:2]) < CACHE_REACH[0] and abs(here[2] - CACHE[2]) < CACHE_REACH[1]:
            self.stats["arms_cache"] = 1

    def _machines(self):
        """FBI headquarters: the computers, the telex and the projector. Pressed, each one moves to its second position
        (a computer goes back to its first when it's pressed again)."""
        for a in self._scene.get("gadgets", []) if "key_num" in self.off else ():
            if self.proc.read(a + self.off["key_num"], 1)[0] == 1:
                self._used.add(self._name(a))
        self._max("fbi_gadgets", len(self._used))
        if PROJECTOR in self._used:
            self.stats["fbi_projector"] = 1

    def _steam(self, player):
        """The last fight: a missile that's shot lets out steam. It dazes the Mongoose when he's next to it (not in the
        fight's last part), and slows XIII down and turns everything red when he is."""
        run = self.run
        for mind in self._scene.get("mongoose", [])[:1]:
            doing = self._state(mind)
            if doing in FIGHT_AHEAD:
                run["fight"] = True                  # seen from its start
            dazed = "Vapor" in doing
            if dazed and not self._dazed:
                run["dazed"] += 1
                self._max("mongoose_dazed_max", run["dazed"])
            self._dazed = dazed
            if "speed_limit" in self.off and doing.startswith("STA_Phase0") and \
                    struct.unpack("<f", self.proc.read(player + self.off["speed_limit"], 4))[0] < STEAMED:
                run["steamed"] = True

    # -- breakable props ---------------------------------------------------------------------------
    def _props(self, heads, level):
        """Spring break and the punching bag: what's been broken in one map. The game swaps a broken shutter for a
        broken-looking one; the bag, once hit, leaks its sand ("Opening") until it hangs empty ("Open")."""
        off, cls_at = self.off, self.objs.layout["obj_class"]
        if "static_mesh" not in off or level not in (BEACH_HOUSE, GYM):
            return
        kind = lambda h: self.class_name.get(int.from_bytes(h[cls_at:cls_at + 4], "little"), "")   # noqa: E731
        try:
            if level == BEACH_HOUSE and "broken_mesh" in off:
                things = [a for a, h in heads.items() if kind(h) == "BreakableMover" and self._top(a) == BEACH_HOUSE]
                if things and all(self._u32(a + off["static_mesh"]) == self._u32(a + off["broken_mesh"]) for a in things):
                    self.stats["spring_break"] = 1
            elif level == GYM:
                for a, h in heads.items():
                    if kind(h) != "SMActorRotating" or self._top(a) != GYM:
                        continue
                    mesh = self._u32(a + off["static_mesh"])
                    name = self.objs.name(self._u32(mesh + self.objs.layout["obj_name"])).lower() if mesh else ""
                    if name.startswith("amsacsable") and self._state(a) in ("Opening", "Open"):
                        self.stats["punching_bag"] = 1
        except OSError:
            pass

    # -- who's there -------------------------------------------------------------------------------
    def _forget(self, pawns):
        """What was known about these: they're gone, and the game gives their memory to someone else."""
        for known in (self._dead, self._stunned, self._alerted, self._stripped):
            known.difference_update(pawns)
        for p in pawns:
            self._hp.pop(p, None)
            self._who.pop(p, None)
            self._armed.pop(p, None)
            self._pieces.pop(p, None)

    def _new_pawns(self, pawns: list[int]):
        """A fresh list of everyone in the level. When XIII himself is new (a level, a save or a checkpoint just
        loaded, or the app only started now), the bodies already lying there aren't new kills."""
        before = set(self._pawns)
        self._pawns = pawns
        self._forget(before - set(pawns))
        try:
            me = [p for p in pawns if self._cls(p) == "XIIIPlayerPawn"]
        except OSError:
            me = []
        if me and all(p in before for p in me):
            return
        self._forget(set(pawns))
        for p in pawns:
            try:
                if self._i32(p + self.off["health"]) <= 0:
                    self._dead.add(p)
                elif self.class_name.get(self._u32(p + self.off["hit_type"]), "") in STUNS:
                    self._stunned.add(p)
            except OSError:
                continue

    # -- one look at the game --------------------------------------------------------------------
    def _look_for_flying(self, player):
        if not player or "controller" not in self.off:
            return
        try:                                     # (his body from the level before may be something else by now)
            mind = self._u32(player + self.off["controller"]) if self._cls(player) == "XIIIPlayerPawn" else 0
            if mind and self._is_a(self._u32(mind + self.objs.layout["obj_class"]), "PlayerController") \
                    and self._flag(mind, "flying"):
                self._cheated("flying")
        except OSError:
            pass

    def step(self, now: float):
        off = self.off
        self._look_for_flying(self._player)      # before a level's end, or anything else, is noted
        if now - self._last_scan > RESCAN and not self._fanning:
            self._last_scan = now
            cls_at = self.objs.layout["obj_class"]
            heads = self.objs.headers()
            self._learn_more(heads, now)
            self._new_pawns([a for a, h in heads.items()
                             if int.from_bytes(h[cls_at:cls_at + 4], "little") in self.pawn_classes])
            games = [a for a, h in heads.items()
                     if int.from_bytes(h[cls_at:cls_at + 4], "little") in self.game_classes]
            level, game = self._map(games)           # the newest: old maps linger until cleaned up
            if level:
                with self._lock:
                    if "difficulty" in off:
                        self.stats["difficulty"] = self.proc.read(game + off["difficulty"], 1)[0]
                    self._enter(level, now)
                    d = self.stats["difficulty"]
                    if level not in NOT_LEVELS:
                        r = self.run
                        r["easiest"] = d if r["easiest"] is None else min(r["easiest"], d)
                    self._props(heads, level)
                    self._level_scene(heads, level)
                self._level_info(heads, level)
        player = None
        for p in self._pawns:
            try:
                if self._cls(p) == "XIIIPlayerPawn" and self._i32(p + off["health"]) > 0:
                    player = p
                    if self._top(p) == self.run["level"]:    # not one left over from the map before
                        break
            except OSError:
                continue
        with self._lock:
            self._look_for_flying(player)
            self._look_at_player(player, now)
            self._look_at_pawns(player, now)

    def _look_at_player(self, player, now):
        off = self.off
        if player != self._player:
            self._player, self._health, self._last_hook, self._hook_chain = player, None, None, 0
            self._inv = None                     # a new body (respawn, new map): take its inventory as is
            if player:
                self._new_life(player)
                if self._top(player) == self.run["level"]:       # (not the next level's body, seen before the level is)
                    self.run.update(attempt_heals=0, fight=False, dazed=0, steamed=False)    # a new attempt: from here again
                    self._dazed = False
                self._path = []
                self._docs_attempt = 0
        if not player:
            return
        if self._top(player) == self.run["level"]:
            self._alive = player                 # the body XIII was last alive in (not one left over from another map)
        if self._clock_of:
            t = struct.unpack("<f", self.proc.read(self._clock_of + self.off["clock"], 4))[0]
            if t >= self.run["clock"]:                   # less: the next level's, before its scan
                self.run["clock"] = t
        held = self._weapon_of(player)
        if held.startswith("deco"):
            self._object = (held, now)
        self._look_around(player)
        settled = now - self.run["started"] > SETTLE
        hp = self._i32(player + off["health"])
        if hp > 0:
            self.run["end_health"] = hp
        if self._health is not None and hp < self._health and settled:
            self.run["damaged"] = True
            self._clean_streak = 0
        self._health = hp
        # What's carried: item class -> charge.
        inv, node, grapple = {}, self._u32(player + off["inventory"]), 0
        for _ in range(64):
            if not node:
                break
            c = self._cls(node).lower()
            if c == "hook":
                grapple = node
            inv[c] = max(inv.get(c, 0), self._i32(node + off["charge"]))
            if c == "magnum" and "reload" in off:
                r = self.proc.read(node + off["reload"], 1)[0]
                if self._magnum_reload is not None and r > self._magnum_reload:
                    self._cowboy = 0                    # reloaded: a new magazine
                self._magnum_reload = r
            node = self._u32(node + off["inventory"])
        if settled and self._inv is not None:
            # The level ending empties the whole inventory at once: that isn't healing.
            teardown = any(k not in inv for k in self._inv if k not in MEDKITS)
            for k in MEDKITS:
                if inv.get(k, 0) > self._inv.get(k, 0):
                    self._bump("medkits_found", inv[k] - self._inv.get(k, 0))
                elif inv.get(k, 0) < self._inv.get(k, 0) and player == self._player and not teardown:
                    self.run["medkits_used"] += self._inv[k] - inv.get(k, 0)
                    self.run["attempt_heals"] += self._inv[k] - inv.get(k, 0)
            for k in ARMOUR:
                if k in inv and (k not in self._inv or inv[k] > self._inv[k]):
                    self._bump("armour_found")
            for k in DOCUMENTS:
                if k in inv and (k not in self._inv or inv[k] > self._inv[k]):
                    n = max(1, inv[k] - self._inv.get(k, 0))
                    self._bump("documents_found", n)
                    level = self.run.get("level")
                    if level:
                        self._docs_attempt += n
                        self.docs[level] = max(self.docs.get(level, 0), self._docs_attempt)
        skills = sum(1 for k in SKILLS if k in inv)
        self._max("skills_learned", skills)
        if any(k.startswith("casque") for k in inv) and any(k.startswith("gilet") for k in inv):
            self.stats["full_armour"] = 1
        self._inv = inv
        # Grappling hook: from one hook to another without landing. The first one doesn't count: it's no swing yet.
        if "physics" in off and self.proc.read(player + off["physics"], 1)[0] == PHYS_WALKING:
            self._hook_chain, self._last_hook = 0, None
        elif self._on_hook(player) and grapple and "hook_point" in off:
            point = struct.unpack("<3f", self.proc.read(grapple + off["hook_point"], 12))
            if self._last_hook is None or math.dist(point, self._last_hook) > APART:
                if self._last_hook is not None:
                    self._hook_chain += 1
                    self._max("hook_chain_max", self._hook_chain)
                self._last_hook = point

    def cheats(self) -> list[str]:
        return list(self._cheats)

    def _cheated(self, what: str):
        if what not in self._cheats:
            self._cheats.append(what)
            self._count_collections()

    def _flag(self, obj, name) -> bool:
        return bool(obj and name in self.off and self._u32(obj + self.off[name]) & self.mask.get(name, 0))

    def _on_hook(self, player) -> bool:
        """Hanging from the grappling hook, off the ground."""
        ctrl = self._u32(player + self.off["controller"]) if "controller" in self.off else 0
        return self._flag(ctrl, "hooked") and "physics" in self.off \
            and self.proc.read(player + self.off["physics"], 1)[0] != PHYS_WALKING

    def _armour(self, pawn) -> int:
        """How many pieces of armour he wears (a helmet, a vest). A vest takes the bullets until it falls apart."""
        node, pieces = self._u32(pawn + self.off["inventory"]), 0
        for _ in range(32):
            if not node:
                break
            pieces += self._cls(node).lower().startswith(("casque", "gilet"))
            node = self._u32(node + self.off["inventory"])
        return pieces

    def _look_at_pawns(self, player, now):
        off = self.off
        hits = hurt = 0
        for p in self._pawns:
            try:
                if p == player:
                    continue
                hp = self._i32(p + off["health"])
                dmg = self.class_name.get(self._u32(p + off["hit_type"]), "")
                if hp < self._hp.get(p, hp):
                    hits += 1
                    hurt += self._hp[p] - hp
                self._hp[p] = hp
                if hp > 0:
                    if p in self._dead:                  # someone new where a body used to be
                        self._forget([p])
                        self._hp[p] = hp
                    if p not in self._who:
                        self._who[p] = self.objs.name(self._u32(p + self.objs.layout["obj_name"]))
                    if player and "controller" in off and "enemy" in off:
                        ctrl = self._u32(p + off["controller"])
                        if ctrl and self._u32(ctrl + off["enemy"]) == player:
                            self._alerted.add(p)
                            self.run["spotted"] = True
                    pieces = self._armour(p)
                    if pieces < self._pieces.get(p, 0):
                        self._stripped.add(p)
                    self._pieces[p] = pieces
                    weapon = self._weapon_of(p)
                    if weapon:
                        self._armed[p] = weapon
                    if dmg in STUNS and p not in self._stunned and self._u32(p + off["killer"]) in (player, 0):
                        self._stunned.add(p)
                        self._down(p, player, dmg, now)
                    continue
                if p in self._dead:
                    continue
                self._dead.add(p)
                killer = self._u32(p + off["killer"])
                if self._cls(p) == "XIIIPlayerPawn":
                    if p != self._alive or dmg == "Suicided":
                        continue                         # the game clearing him away as a level ends
                    if dmg == "DTDrowned":
                        self.stats["drowned"] = 1
                    self.run["deaths"] += 1
                    self._bump("deaths")
                    self._note(kind="death", damage=dmg)
                    continue
                if self._cls(p) == "Colvert":            # nobody else is after the ducks
                    self._bump("ducks_shot")
                    continue
                if not player or killer != player or (p in self._stunned and dmg in HARMLESS):
                    continue
                self._down(p, player, dmg, now, again=p in self._stunned)
            except OSError:
                continue
        self._revolver(player, hits, hurt, now)

    def _revolver(self, player, hits, hurt, now):
        """Last word: empty a full revolver with the alternate fire, every shot hitting someone: the
        rounds that left the cylinder since the last look, against the enemies hit in that time."""
        self._fanning = False
        if not player or "reload" not in self.off:
            self._burst = None
            return
        w = self._u32(player + self.off["weapon"])
        if not w or self._cls(w).lower() != "magnum":
            self._burst = None
            return
        left = self.proc.read(w + self.off["reload"], 1)[0]
        before = getattr(self, "_cyl_before", left)
        self._cyl_before = left
        shots = max(0, before - left)
        alt = False
        if "alt_fire" in self.off and "controller" in self.off:
            ctrl = self._u32(player + self.off["controller"])
            alt = bool(ctrl) and self.proc.read(ctrl + self.off["alt_fire"], 1)[0] != 0
        self._fanning = alt and (left > 0 or self._burst is not None)
        if self._burst is None and shots and before >= FULL_CYLINDER and alt:
            self._burst = [0, 0, True, now, []]
        if self._burst is None:
            return
        run = self._burst        # [shots, hits, all with the alternate fire, when the last one left, not landed yet]
        run[0] += shots
        run[4] += [now] * shots
        # A hit can show a little after its shot, and two shots into the same man can come in one look: then what they
        # took off him tells how many. A shot that a look HIT_SHOWS later still hasn't landed is a miss.
        landed = min(max(hits, hurt // REVOLVER_DAMAGE), len(run[4]))
        run[1] += landed
        run[4] = [t for t in run[4][landed:] if now - t < HIT_SHOWS]         # the oldest shot's hit comes first
        if shots:
            run[3] = now
            run[2] = run[2] and alt
        if left == 0 and now - run[3] > LANDED or left > before:
            if run[2] and run[0] >= FULL_CYLINDER and run[1] >= run[0]:
                self.stats["last_word"] = 1
            self._burst = None

    def _weapon_of(self, pawn) -> str:
        w = self._u32(pawn + self.off["weapon"])
        return self._cls(w).lower() if w else ""

    def _weapon(self, player, now) -> str:
        """What XIII did it with. A chair breaks as it hits and a bottle is thrown: the hand is empty by then."""
        w = self._weapon_of(player)
        held, when = self._object
        return held if held and w in ("", "fists") and now - when <= BROKEN else w

    def _apart(self, a, b) -> float:
        return math.dist(self._at(a), self._at(b)) if "location" in self.off else 0.0

    def _collect(self, what: str, item: str | None):
        """One more different kind of something, kept for good. In Casual mode or with cheats it's kept apart, until
        it's done again without."""
        fair, casual = self.playthrough[what], self.playthrough[what + CASUAL]
        is_fair = self._fair and not self._cheats
        if not item or item in fair or (item in casual and not is_fair):
            return
        (fair if is_fair else casual).add(item)
        if is_fair:
            casual.discard(item)
        self._count_collections()
        self._save_playthrough()

    def _situational(self, victim, player, w, dmg, bone):
        """What XIII was doing when he got the kill: hanging from the hook, on a zip line, two guns..."""
        off = self.off
        ctrl = self._u32(player + off["controller"]) if "controller" in off else 0
        if self._on_hook(player):
            self._bump("hook_kills")
        if ctrl and self._state(ctrl) == "Tyroling":     # (his speed on the line stays set after the ride)
            self._bump("zipline_kills")
        if w.startswith("arbalete") and (bone in HEAD_BONES or dmg == "DTHeadShot"):
            # Each enemy once per playthrough: reloading and killing the same guard again adds nothing.
            # Enemies placed in a level keep their name every time it loads.
            key = f"{self.run['level']}:{self._who.get(victim) or victim}"
            self._collect("crossbow", key)
        if w == "fusilsnipe" and self._armed.get(victim, "").startswith("fusilsnipe"):
            self.stats["counter_sniper"] = 1
        if self._flag(player, "holding"):
            self._bump("hostage_kills")
        if w == "tknife" and dmg in KNIFED:
            self._max("far_knife", int(self._apart(player, victim) / METRE))

    def _out_of_revolver_ammo(self, player) -> bool:
        """The revolver's very last bullet: its cylinder is empty and there's no spare ammo left either
        (not just the last bullet before a reload). Needs Weapon.AmmoType and Ammunition.AmmoAmount."""
        off = self.off
        if not all(k in off for k in ("reload", "ammo_type", "ammo_amount")):
            return False
        wp = self._u32(player + off["weapon"])
        if not wp or self.proc.read(wp + off["reload"], 1)[0] != 0:
            return False
        ammo = self._u32(wp + off["ammo_type"])
        return bool(ammo) and self._i32(ammo + off["ammo_amount"]) == 0

    def _landed_on(self, victim, dmg) -> bool:
        """Knocked out by XIII coming down on his head: he was right above him, now or a look ago, and falling
        (standing on a ledge up there, he threw something)."""
        if dmg != "DTSureStunned" or len(self._path) < 2 or self._path[0][2] - self._path[1][2] < FALLING:
            return False
        v = self._at(victim)
        return any(at[2] - v[2] > ON_HEAD and math.dist(at[:2], v[:2]) < HEAD_WIDE for at in self._path)

    def _taken_down(self, victim, dmg, w, unseen, killed, stabbed):
        """What counts the same, knocked out or killed."""
        self.run["downs"] += 1
        self._unseen_streak = self._unseen_streak + 1 if unseen else 0
        self._max("unseen_streak_max", self._unseen_streak)
        self._clean_streak += 1
        self._max("clean_kill_streak_max", self._clean_streak)
        self._fist_streak = self._fist_streak + 1 if w == "fists" and not killed else 0
        self._max("fist_ko_streak_max", self._fist_streak)
        if w.startswith("deco"):
            self._bump("improvised_kos")
            self._collect("objects", OBJECTS.get(w))
            if w == "decowball":
                self._bump("cue_ball_kos")
            self._object = ("", 0.0)                 # one object, one man
        if victim in self._stripped and (dmg in MELEE or stabbed or w == "fists" or w.startswith("deco")):
            self.stats["finish_him"] = 1

    def _down(self, victim, player, dmg, now, again=False):
        """XIII took someone down: knocked out or killed. (again: knocked out before, and killed now.)"""
        w = self._weapon(player, now) if player else ""
        landed = bool(player) and self._landed_on(victim, dmg)
        if landed:
            w = "feet"                               # whatever he was holding had nothing to do with it
            self._bump("jump_kos")
        bone = self.objs.name(self._u32(victim + self.off["bone"]))
        unseen, killed = victim not in self._alerted, dmg not in HARMLESS
        stabbed = w == "tknife" and dmg in KNIFED and self._apart(player, victim) < ARMS_LENGTH
        head = killed and (bone in HEAD_BONES or dmg == "DTHeadShot")
        self._note(kind="kill" if killed else "ko", weapon=w, damage=dmg, bone=bone, unseen=unseen)
        if not landed:
            self.run["weapons"].add(w)
        if not again:
            self._taken_down(victim, dmg, w, unseen, killed, stabbed)
        elif killed:
            self._fist_streak = 0                    # shot after all: not a run of fists any more
        if not killed:
            return
        self._bump("kills")
        self.run["kills"] += 1
        self.run["body_shots"] += not head
        if head:
            self.run["headshots"] += 1
            self._max("headshots_level_max", self.run["headshots"])
        if unseen and stabbed:
            self._bump("unseen_stabs")
        self._situational(victim, player, w, dmg, bone)
        self._collect("guns", {"DTGrenaded": "grenade", "DTRocketed": "bazooka"}.get(dmg) or GUNS.get(w))
        self._sniper_streak = self._sniper_streak + 1 if w == "fusilsnipe" else 0
        self._max("sniper_streak_max", self._sniper_streak)
        if w == "magnum":
            self._cowboy += 1
            self._max("cowboy_max", self._cowboy)
            if head and self._out_of_revolver_ammo(player):
                self._bump("last_bullet_kills")          # a headshot with the very last revolver bullet
        for kind, stat in (("DTGrenaded", "grenade_multi_max"), ("DTRocketed", "rocket_multi_max")):
            if dmg == kind:
                recent = [t for t in self._recent[kind] if now - t <= MULTI_WINDOW] + [now]
                self._recent[kind] = recent
                self._max(stat, len(recent))
