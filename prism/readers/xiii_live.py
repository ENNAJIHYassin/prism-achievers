# SPDX-License-Identifier: GPL-3.0-or-later
"""Live XIII - Classic (2003): kills, knockouts, deaths, damage, pickups and difficulty, read by name
from the running game (unreal_objects.py: Core.dll's object list, every property found by its name).

Everything comes from what the game itself keeps on each character and item:
    Pawn.Health / PawnKiller / HitDamageType / LastBoneHit   who killed whom, with what, where hit
    Pawn.Weapon, Actor.Inventory (a chain), Inventory.Charge  what the player holds and carries
    Controller.Enemy                                          a guard that has spotted the player
    GameInfo.Difficulty                                       0 Arcade, 1 Normal, 2 Realistic, 3 XXX
    XIIIPlayerController.HookUsed, Actor.Physics              grappling hook swings
Bodies only stay a moment, so a background thread looks several times a second; the tracker reads
the totals (read()) on its own beat.

Stats (all for this game session; the set's counters add sessions up where it needs a total):
    difficulty, kills, headshots_level_max, fist_ko_streak_max, unseen_streak_max, unseen_stabs,
    clean_kill_streak_max, medkits_found, cowboy_max, last_bullet_kills, sniper_streak_max,
    grenade_multi_max, rocket_multi_max, lockpicks_used, armour_found, full_armour, hook_chain_max,
    improvised_kos, drowned, untouched_levels, pacifist_levels, documents_found, skills_learned,
    finish_him, last_word, unseen_levels; "docs:<map>": documents picked up there (most in one attempt),
    spring_break (every prop in the beach house broken), punching_bag (the FBI gym's bag knocked down),
    deaths, credits (the ending credits reached from the last level), level (the map being played now)
Levels finished, by map name (read() with "done:<map>" / "secs:<map>"): a level counts as finished when the
game goes straight from it to another level or to the credits; secs is how long the last life on it took.
"""
from __future__ import annotations

import json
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
    "reload": ("Weapon", "ReloadCount"), "hook": ("XIIIPlayerController", "HookUsed"),
    "ammo_type": ("Weapon", "AmmoType"), "ammo_amount": ("Ammunition", "AmmoAmount"),
    "alt_fire": ("PlayerController", "bAltFire"),
    "draw_type": ("Actor", "DrawType"), "static_mesh": ("Actor", "StaticMesh"),
    "tyrol_speed": ("XIIIPlayerController", "fTyrolSpeed"),
}
NEEDED = ("health", "killer", "hit_type", "bone", "weapon", "inventory", "charge")
OFFSET_AT = 0x34        # UProperty.Offset in this build
SUPER_AT = 0x28         # UStruct.SuperField (parent class)
TICK = 0.15
RESCAN = 1.0
MULTI_WINDOW = 1.0      # kills this close together count as "at once" (one grenade, one rocket)
SETTLE = 4.0            # a level's opening seconds: the scripts set health, give items
STUNS = {"DTStunned", "DTSureStunned"}
HEAD_BONES = {"X Head"}
MEDKITS = ("medkit", "fullmedkit")          # class names compared in lower case
ARMOUR = ("casque", "casquemk2", "giletmk1", "giletmk2")
PHYS_WALKING = 1

STATS = ("difficulty", "kills", "headshots_level_max", "fist_ko_streak_max", "unseen_streak_max", "unseen_stabs",
         "clean_kill_streak_max", "medkits_found", "cowboy_max", "last_bullet_kills", "sniper_streak_max",
         "grenade_multi_max", "rocket_multi_max", "lockpicks_used", "armour_found", "full_armour", "hook_chain_max",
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
         "mongoose_few_heals")       # the Mongoose's level finished healing at most MONGOOSE_HEALS times in one attempt
ASYLUM, CLAN_MEETING, SPADS_CAMP = "prock01a", "sanc02a", "spads02a"
MONGOOSE = "ssh102b"             # the last level: the fight with the Mongoose (his death is scripted, not a kill)
MONGOOSE_HEALS = 5               # medkits used in the attempt that beats him, counted from the last death or load
FIRST_LEVEL = "plage00"          # a new game starts here: a new playthrough
IMPROVISED = ("fists",)        # plus any "deco..." object
REALISTIC = 2                    # Realistic or harder (XXX is 3)
BEACH_HOUSE = "plage01"          # the beach house: its breakable props (BreakableMover)
GYM = "amos01"                   # FBI headquarters: the punching bag (sandbag mesh "AMsacsable...")
DT_NONE = 0                      # Actor.DrawType of something no longer drawn (broken, gone)
DOCUMENTS = ("xiiidocuments",)
SKILLS = ("breathskill", "sniperskill", "stunningskill", "sixsenseskill", "dualweaponskill", "firstaidskill",
          "silentwalkskill", "picklockskill")
MELEE = {"DTFisted", "DTBladeCut", "DTCouDCross"}
FULL_CYLINDER = 6
CREDITS = "mapcredits"
NOT_LEVELS = {"entry", "mapmenu", CREDITS, "empty", "transient"}


class Engine:
    def __init__(self, proc, start_thread: bool = True, store: Path | None = None):
        """store: a small file for what lasts a whole playthrough (unique enemies), across game sessions."""
        self.proc = proc
        self.store = store
        self.playthrough = self._load_playthrough()
        self.stats = {k: 0 for k in STATS}
        self.stats["crossbow_headshots"] = len(self.playthrough["crossbow"])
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
        self._body_since = 0.0                # when the current player body appeared (a load or a respawn)
        self._lock = threading.Lock()
        self.objs = unreal_objects.Objects(proc)
        self.ok = self.objs.ok
        self.error = self.objs.error
        if not self.ok:
            return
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
        self._player = None
        self._health = None
        self._recent = {"DTGrenaded": [], "DTRocketed": []}
        self._fist_streak = self._unseen_streak = self._clean_streak = self._sniper_streak = 0
        self._cowboy, self._magnum_reload = 0, None
        self._hook_chain, self._last_hook = 0, 0
        self._armoured: set[int] = set()        # enemies seen wearing a helmet or vest
        self._stripped: set[int] = set()        # ... and seen without it afterwards
        self._hp: dict[int, int] = {}           # enemies' health last time (for hits)
        self._who: dict[int, str] = {}          # each enemy's own name, taken while it's alive
        self._burst = None                      # revolver alt-fire run: [shots, hits, clean]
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
        return {"crossbow": set(data.get("crossbow", []))}

    def _save_playthrough(self):
        if not self.store:
            return
        try:
            tmp = self.store.with_suffix(".tmp")
            tmp.write_text(json.dumps({"crossbow": sorted(self.playthrough["crossbow"])}), encoding="utf-8")
            tmp.replace(self.store)
        except OSError:
            pass

    def _new_playthrough(self):
        self.playthrough = {"crossbow": set()}
        self.stats["crossbow_headshots"] = 0
        self._save_playthrough()

    # -- setup -----------------------------------------------------------------------------------
    def _learn(self):
        rows = self.objs.describe(self.objs.headers())
        self.class_name = {a: n for a, n, c, o in rows if c == "Class"}
        self.names_of = {a: n for a, n, c, o in rows}
        self.off = {}
        for a, n, c, o in rows:
            if c.endswith("Property"):
                for k, (cls, prop) in PROPS.items():
                    if o == cls and n == prop:
                        self.off[k] = self.objs.u32(a + OFFSET_AT)
        missing = [k for k in NEEDED if k not in self.off]
        if missing:
            raise KeyError(f"properties not found: {missing}")
        self.pawn_classes = {a for a in self.class_name if self._is_a(a, "Pawn")}
        # The menu and credits maps may run a plain GameInfo or another subclass: any of them names the map.
        self.game_classes = {a for a in self.class_name if self._is_a(a, "GameInfo")}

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
            self._stop.wait(max(0.0, TICK - (time.monotonic() - t)))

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
                    "weapons": set(), "body_shots": 0, "downs": 0, "attempt_heals": 0}

    def _enter(self, level, now):
        """A new map is being played. Coming straight from another level means that one was finished;
        the same map again is a reload after dying (the run goes on); the menu ends it unfinished."""
        prev = self.run["level"]
        if level == prev:
            return
        finished = bool(prev) and prev not in NOT_LEVELS and (level not in NOT_LEVELS or level == CREDITS) \
            and now - self.run["started"] > SETTLE
        if finished:
            self.done[prev] = 1
            self.secs[prev] = round(now - (self._body_since or self.run["started"]), 1)
            if level == CREDITS:
                self.stats["credits"] = 1
            if not self.run["damaged"]:
                self._bump("untouched_levels")
            if self.run["kills"] == 0:
                self._bump("pacifist_levels")
            if not self.run["spotted"]:
                self._bump("unseen_levels")
            self._challenges(self.run)
        if level in NOT_LEVELS and prev and prev not in NOT_LEVELS:
            self._clean_levels = 0                   # back to the menu: the run of levels is over
        if level == FIRST_LEVEL and (prev is None or prev in NOT_LEVELS):
            self._new_playthrough()                  # a new game from the menu
        self._reset_run(level)
        self.run["started"] = now

    def _challenges(self, run):
        """A finished level run. Only runs played wholly on Realistic or XXX count for the Realistic ones."""
        realistic = run["easiest"] is not None and run["easiest"] >= REALISTIC
        self._clean_levels = self._clean_levels + 1 if realistic and run["deaths"] == 0 else 0
        self._max("clean_level_streak_max", self._clean_levels)
        if realistic and run.get("end_health") is not None and 0 < run["end_health"] <= 5:
            self.stats["by_a_thread"] = 1
        if realistic and run["level"] == CLAN_MEETING and not run["spotted"]:
            self.stats["uninvited_guest"] = 1
        if realistic and run["level"] == ASYLUM and run["downs"] >= 5 and \
                all(w in IMPROVISED or w.startswith("deco") for w in run["weapons"]):
            self.stats["unarmed_asylum"] = 1
        if realistic and run["level"] == SPADS_CAMP and not run["spotted"] and run["kills"] >= 1:
            self.stats["silent_camp"] = 1
        if run["level"] == MONGOOSE and run["attempt_heals"] <= MONGOOSE_HEALS:     # any difficulty
            self.stats["mongoose_few_heals"] = 1

    # -- breakable props ---------------------------------------------------------------------------
    def _props(self, heads, level):
        """Spring break and the punching bag: props in one map that stop being drawn once broken."""
        off, cls_at = self.off, self.objs.layout["obj_class"]
        if "draw_type" not in off or level not in (BEACH_HOUSE, GYM):
            return
        kind = lambda h: self.class_name.get(int.from_bytes(h[cls_at:cls_at + 4], "little"), "")   # noqa: E731
        try:
            if level == BEACH_HOUSE:
                movers = [a for a, h in heads.items() if kind(h) == "BreakableMover" and self._top(a) == BEACH_HOUSE]
                if movers and all(self.proc.read(a + off["draw_type"], 1)[0] == DT_NONE for a in movers):
                    self.stats["spring_break"] = 1
            elif "static_mesh" in off:
                for a, h in heads.items():
                    if not kind(h).endswith("Mover"):
                        continue
                    mesh = self._u32(a + off["static_mesh"])
                    name = self.objs.name(self._u32(mesh + self.objs.layout["obj_name"])).lower() if mesh else ""
                    drawn = self.proc.read(a + off["draw_type"], 1)[0] != DT_NONE
                    if name.startswith("amsacsable"):
                        self._bag_seen = True
                        if not drawn:
                            self.stats["punching_bag"] = 1
                    elif name.startswith("sacsablaoff") and drawn and getattr(self, "_bag_seen", False):
                        self.stats["punching_bag"] = 1          # the knocked-down bag is showing
        except OSError:
            pass

    # -- one look at the game --------------------------------------------------------------------
    def step(self, now: float):
        off = self.off
        if now - self._last_scan > RESCAN:
            self._last_scan = now
            cls_at = self.objs.layout["obj_class"]
            heads = self.objs.headers()
            self._pawns = [a for a, h in heads.items()
                           if int.from_bytes(h[cls_at:cls_at + 4], "little") in self.pawn_classes]
            games = [a for a, h in heads.items()
                     if int.from_bytes(h[cls_at:cls_at + 4], "little") in self.game_classes]
            if games:
                game = games[-1]                     # the newest: old maps linger until cleaned up
                level = self._top(game)
                with self._lock:
                    if "difficulty" in off:
                        self.stats["difficulty"] = self.proc.read(game + off["difficulty"], 1)[0]
                    self._enter(level, now)
                    d = self.stats["difficulty"]
                    if level not in NOT_LEVELS:
                        r = self.run
                        r["easiest"] = d if r["easiest"] is None else min(r["easiest"], d)
                    self._props(heads, level)
        player = None
        for p in self._pawns:
            try:
                if self._cls(p) == "XIIIPlayerPawn" and self._i32(p + off["health"]) > 0:
                    player = p
                    break
            except OSError:
                continue
        with self._lock:
            self._look_at_player(player, now)
            self._look_at_pawns(player, now)

    def _look_at_player(self, player, now):
        off = self.off
        if player != self._player:
            self._player, self._health, self._last_hook, self._hook_chain = player, None, 0, 0
            self._inv = None                     # a new body (respawn, new map): take its inventory as is
            if player:
                self._body_since = now
                self.run["attempt_heals"] = 0    # a new attempt: heals count again from here
                self._docs_attempt = 0
        if not player:
            return
        settled = now - self.run["started"] > SETTLE
        hp = self._i32(player + off["health"])
        if hp > 0:
            self.run["end_health"] = hp
        if self._health is not None and hp < self._health and settled:
            self.run["damaged"] = True
            self._clean_streak = 0
        self._health = hp
        # What's carried: item class -> charge.
        inv, node = {}, self._u32(player + off["inventory"])
        for _ in range(64):
            if not node:
                break
            c = self._cls(node).lower()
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
            if "lockpick" in self._inv and inv.get("lockpick", 0) < self._inv["lockpick"]:
                self._bump("lockpicks_used", self._inv["lockpick"] - inv.get("lockpick", 0))
        skills = sum(1 for k in SKILLS if k in inv)
        self._max("skills_learned", skills)
        if any(k.startswith("casque") for k in inv) and any(k.startswith("gilet") for k in inv):
            self.stats["full_armour"] = 1
        self._inv = inv
        # Grappling hook: hooks reached one after another without landing.
        if "hook" in off and self.objs.layout.get("obj_outer") is not None:
            ctrl = self._u32(player + off["controller"]) if "controller" in off else 0
            hook = self._u32(ctrl + off["hook"]) if ctrl else 0
            if "physics" in off and self.proc.read(player + off["physics"], 1)[0] == PHYS_WALKING:
                self._hook_chain = 0
            elif hook and hook != self._last_hook:
                self._hook_chain += 1
                self._max("hook_chain_max", self._hook_chain)
            self._last_hook = hook or self._last_hook

    def _wears_armour(self, pawn) -> bool:
        node = self._u32(pawn + self.off["inventory"])
        for _ in range(32):
            if not node:
                return False
            if self._cls(node).lower().startswith(("casque", "gilet")):
                return True
            node = self._u32(node + self.off["inventory"])
        return False

    def _look_at_pawns(self, player, now):
        off = self.off
        hits = 0
        for p in self._pawns:
            try:
                if p == player:
                    continue
                hp = self._i32(p + off["health"])
                dmg = self.class_name.get(self._u32(p + off["hit_type"]), "")
                if hp < self._hp.get(p, hp):
                    hits += 1
                self._hp[p] = hp
                if hp > 0:
                    if p not in self._who:
                        self._who[p] = self.objs.name(self._u32(p + self.objs.layout["obj_name"]))
                    if player and "controller" in off and "enemy" in off:
                        ctrl = self._u32(p + off["controller"])
                        if ctrl and self._u32(ctrl + off["enemy"]) == player:
                            self._alerted.add(p)
                            self.run["spotted"] = True
                    armour = self._wears_armour(p)
                    if armour:
                        self._armoured.add(p)
                    elif p in self._armoured:
                        self._stripped.add(p)
                    if dmg in STUNS and p not in self._stunned and self._u32(p + off["killer"]) in (player, 0):
                        self._stunned.add(p)
                        self._knockout(player)
                    continue
                if p in self._dead:
                    continue
                self._dead.add(p)
                killer = self._u32(p + off["killer"])
                if self._cls(p) == "XIIIPlayerPawn":
                    if dmg == "DTDrowned":
                        self.stats["drowned"] = 1
                    self.run["deaths"] += 1
                    self._bump("deaths")
                    self._note(kind="death", damage=dmg)
                    continue
                if not player or killer != player:
                    continue
                self._kill(p, player, dmg, now)
            except OSError:
                continue
        self._revolver(player, hits=hits)

    def _revolver(self, player, hits):
        """Last word: empty a full revolver with the alternate fire, every shot hitting someone: the
        rounds that left the cylinder since the last look, against the enemies hit in that time."""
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
        if self._burst is None and shots and before >= FULL_CYLINDER and alt:
            self._burst = [0, 0, True]
        if self._burst is not None and shots:
            self._burst[0] += shots
            self._burst[1] += hits
            if not alt or hits < shots:
                self._burst[2] = False
            if left == 0:
                if self._burst[2] and self._burst[0] >= FULL_CYLINDER:
                    self.stats["last_word"] = 1
                self._burst = None

    def _weapon(self, player) -> str:
        w = self._u32(player + self.off["weapon"])
        return self._cls(w).lower() if w else ""

    def _situational(self, victim, player, w, dmg, bone):
        """What XIII was doing when he got the kill: hanging from the hook, on a zip line, two guns..."""
        off = self.off
        ctrl = self._u32(player + off["controller"]) if "controller" in off else 0
        if ctrl and "hook" in off and self._u32(ctrl + off["hook"]) and "physics" in off \
                and self.proc.read(player + off["physics"], 1)[0] != PHYS_WALKING:
            self._bump("hook_kills")
        if ctrl and "tyrol_speed" in off and struct.unpack("<f", self.proc.read(ctrl + off["tyrol_speed"], 4))[0] > 0:
            self._bump("zipline_kills")
        if w.startswith("arbalete") and (bone in HEAD_BONES or dmg == "DTHeadShot"):
            # Each enemy once per playthrough: reloading and killing the same guard again adds nothing.
            # Enemies placed in a level keep their name every time it loads.
            key = f"{self.run['level']}:{self._who.get(victim) or victim}"
            if key not in self.playthrough["crossbow"]:
                self.playthrough["crossbow"].add(key)
                self.stats["crossbow_headshots"] = len(self.playthrough["crossbow"])
                self._save_playthrough()
        vw = self._u32(victim + off["weapon"])
        if w == "fusilsnipe" and vw and self._cls(vw).lower() == "fusilsnipe":
            self.stats["counter_sniper"] = 1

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

    def _knockout(self, player):
        w = self._weapon(player) if player else ""
        self._note(kind="ko", weapon=w)
        self.run["downs"] += 1
        self.run["weapons"].add(w)
        if w == "fists":
            self._fist_streak += 1
            self._max("fist_ko_streak_max", self._fist_streak)
        else:
            self._fist_streak = 0
        if w.startswith("deco"):
            self._bump("improvised_kos")

    def _kill(self, victim, player, dmg, now):
        w = self._weapon(player)
        bone = self.objs.name(self._u32(victim + self.off["bone"]))
        unseen = victim not in self._alerted
        self._note(kind="kill", weapon=w, damage=dmg, bone=bone, unseen=unseen)
        self._bump("kills")
        self.run["kills"] += 1
        self.run["downs"] += 1
        self.run["weapons"].add(w)
        if bone in HEAD_BONES or dmg == "DTHeadShot":
            self.run["headshots"] += 1
            self._max("headshots_level_max", self.run["headshots"])
        else:
            self.run["body_shots"] += 1
        if w == "fists" or dmg == "DTFisted":
            self._fist_streak += 1
            self._max("fist_ko_streak_max", self._fist_streak)
        else:
            self._fist_streak = 0
        if w.startswith("deco"):
            self._bump("improvised_kos")
        self._unseen_streak = self._unseen_streak + 1 if unseen else 0
        self._max("unseen_streak_max", self._unseen_streak)
        if unseen and dmg == "DTBladeCut":
            self._bump("unseen_stabs")
        self._situational(victim, player, w, dmg, bone)
        if victim in self._stripped and (dmg in MELEE or w == "fists" or w.startswith("deco")):
            self.stats["finish_him"] = 1
        self._clean_streak += 1
        self._max("clean_kill_streak_max", self._clean_streak)
        self._sniper_streak = self._sniper_streak + 1 if w == "fusilsnipe" else 0
        self._max("sniper_streak_max", self._sniper_streak)
        if w == "magnum":
            self._cowboy += 1
            self._max("cowboy_max", self._cowboy)
            if (bone in HEAD_BONES or dmg == "DTHeadShot") and self._out_of_revolver_ammo(player):
                self._bump("last_bullet_kills")          # a headshot with the very last revolver bullet
        for kind, stat in (("DTGrenaded", "grenade_multi_max"), ("DTRocketed", "rocket_multi_max")):
            if dmg == kind:
                recent = [t for t in self._recent[kind] if now - t <= MULTI_WINDOW] + [now]
                self._recent[kind] = recent
                self._max(stat, len(recent))
