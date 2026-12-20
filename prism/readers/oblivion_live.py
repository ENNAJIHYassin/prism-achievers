# SPDX-License-Identifier: GPL-3.0-or-later
"""Live Oblivion reading: quest stages and the player's faction ranks straight from the running game.

Read-only, nothing to install, nothing to hunt for: the engine has been mapped for 20 years. Addresses
and layouts are the ones xOBSE (github.com/llde/xOBSE, the community script extender) uses for the
only PC build there is, 1.2.0.416 (Steam, GOG and the patched disc all share it), and were checked
against Oblivion.exe itself:

  form table   NiTPointerMap<TESForm> at 0x00B0613C (what LookupFormByID, 0x0046B250, searches):
               +4 bucket count, +8 buckets; entry = {next, formID, form}; bucket = formID % count
  TESForm      +0x0C formID
  TESQuest     +0x40 stage list (tList: {item, next}); stage = {u8 index, u8 done, ...}
               (done is what the game's own GetStageDone reads: TESQuest 0x00529B30 returns byte +1)
  TESNPC       +0x24 TESActorBaseData, its faction list at +0x18 (so +0x3C): {data, next};
               data = {TESFaction*, s8 rank}. The player's base form is 0x00000007.

Before reading anything it checks the bytes of LookupFormByID, so another build is never misread:
the set then falls back to save files.

Plugins (Knights.esp, ...): a plugin's FormIDs carry its place in the player's load order as the top
byte, and that differs from PC to PC. A set names one of the plugin's quests and its stage numbers (a
"probe", taken from the plugin file when the set is made); the reader looks that quest up under each
load-order slot once and keeps the slot whose quest has those stages. Nothing to configure.
"""
from __future__ import annotations

FORM_MAP = 0x00B0613C
LOOKUP_FORM_BY_ID = 0x0046B250
# The first bytes of LookupFormByID in 1.2.0.416: push ecx; mov ecx,[esp+8]; lea eax,[esp]; push eax;
# push ecx; mov ecx, 0x00B0613C
SIGNATURE = bytes.fromhex("51 8B 4C 24 08 8D 04 24 50 51 B9 3C 61 B0 00")
PLAYER_BASE = 0x00000007
QUEST_STAGES = 0x40
NPC_FACTIONS = 0x24 + 0x18
MAX_LIST = 4096           # never follow a broken list forever


PROBE_RETRY = 10.0        # seconds before looking for a plugin again that wasn't found


def split(key: str) -> tuple[str, int]:
    """"Knights.esp:002D41" -> ("knights.esp", 0x002D41)."""
    plugin, local = key.split(":")
    return plugin.lower(), int(local, 16) & 0xFFFFFF


def form_id(key: str) -> int:
    """"Oblivion.esm:01E723" -> 0x0001E723. Oblivion.esm always loads first (index 0); other plugins
    need Engine.resolve, which finds their load-order slot."""
    plugin, local = split(key)
    if plugin != "oblivion.esm":
        raise ValueError(f"{plugin} forms need the plugin's load-order slot: use Engine.resolve")
    return local


class Engine:
    """One per attached game process. Forms from the game's data files stay at the same address for
    the whole run, so each is looked up once."""

    def __init__(self, proc):
        self.proc = proc
        self.ok = self._check()
        self._forms: dict[int, int | None] = {}
        self._slots: dict[str, int] = {"oblivion.esm": 0}
        self._missed: dict[str, float] = {}

    def _check(self) -> bool:
        try:
            return self.proc.read(LOOKUP_FORM_BY_ID, len(SIGNATURE)) == SIGNATURE
        except OSError:
            return False

    def _u32(self, addr: int) -> int:
        return self.proc.read_value(addr, "u32")

    def lookup(self, fid: int) -> int | None:
        """The TESForm for a FormID, or None (not loaded yet: the main menu)."""
        if fid in self._forms and self._forms[fid]:
            return self._forms[fid]
        count, buckets = self._u32(FORM_MAP + 4), self._u32(FORM_MAP + 8)
        if not count or not buckets:
            return None
        entry = self._u32(buckets + 4 * (fid % count))
        for _ in range(MAX_LIST):
            if not entry:
                break
            if self._u32(entry + 4) == fid:
                form = self._u32(entry + 8)
                if form and self._u32(form + 0x0C) == fid:
                    self._forms[fid] = form
                    return form
                break
            entry = self._u32(entry)
        return None

    def stages(self, quest_fid: int) -> set[int] | None:
        """The stage numbers a loaded quest has, or None if there's no such quest."""
        quest = self.lookup(quest_fid)
        if quest is None:
            return None
        out, node = set(), quest + QUEST_STAGES
        for _ in range(MAX_LIST):
            item = self._u32(node)
            if item:
                out.add(self.proc.read_value(item, "u8"))
            node = self._u32(node + 4)
            if not node:
                break
        return out

    def slot(self, plugin: str, probe: dict | None) -> int | None:
        """A plugin's load-order slot (the top byte of its FormIDs), found with the set's probe quest."""
        plugin = plugin.lower()
        if plugin in self._slots:
            return self._slots[plugin]
        if not probe:
            return None
        import time
        now = time.monotonic()
        if now - self._missed.get(plugin, -PROBE_RETRY) < PROBE_RETRY:
            return None
        local = int(probe["quest"], 16) & 0xFFFFFF
        want = set(probe["stages"])
        taken = set(self._slots.values())
        for top in range(1, 0xFF):
            if top in taken:
                continue
            got = self.stages((top << 24) | local)
            if got is not None and want <= got:
                self._slots[plugin] = top
                self._missed.pop(plugin, None)
                return top
        self._missed[plugin] = now          # not loaded (yet): try again in a while
        return None

    def resolve(self, key: str, probe: dict | None = None) -> int | None:
        """A set's "<plugin>:<id>" as the running game's FormID, or None if the plugin isn't loaded."""
        plugin, local = split(key)
        top = self.slot(plugin, probe)
        return None if top is None else (top << 24) | local

    def stage_done(self, quest_fid: int, stage: int) -> bool | None:
        quest = self.lookup(quest_fid)
        if quest is None:
            return None
        node = quest + QUEST_STAGES
        for _ in range(MAX_LIST):
            item = self._u32(node)
            if item and self.proc.read_value(item, "u8") == stage:
                return self.proc.read_value(item + 1, "u8") != 0
            node = self._u32(node + 4)
            if not node:
                break
        return False

    def faction_rank(self, faction_fid: int) -> int | None:
        """The player's rank in a faction, or None if not a member (or the game isn't loaded)."""
        npc = self.lookup(PLAYER_BASE)
        if npc is None:
            return None
        node = npc + NPC_FACTIONS
        for _ in range(MAX_LIST):
            data = self._u32(node)
            if data:
                faction = self._u32(data)
                if faction and self._u32(faction + 0x0C) == faction_fid:
                    return self.proc.read_value(data + 4, "i8")
            node = self._u32(node + 4)
            if not node:
                break
        return None

    def read(self, spec: dict):
        """A set field's "oblivion" spec: {"quest": key, "stage": n} -> 1/0, {"faction": key} -> rank.
        Keys from plugins other than Oblivion.esm come with "probe": {"quest": id, "stages": [...]}."""
        if not self.ok:
            return None
        fid = self.resolve(spec.get("quest") or spec["faction"], spec.get("probe"))
        if fid is None:
            return None
        if "quest" in spec:
            done = self.stage_done(fid, spec["stage"])
            return None if done is None else int(done)
        return self.faction_rank(fid)
