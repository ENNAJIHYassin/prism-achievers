# SPDX-License-Identifier: GPL-3.0-or-later
"""A set file from the maker's side: start one, describe its rules in words, check it, pack it to send.

Used by the set maker (make_set.py). check() is also what a reviewer runs on a file someone sent:
    python -m prism make-set --check some_game.json
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

from prism.core import order, safe_expr, set_origin, tags, tiers
from prism.core import tracker

ID = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*\Z")
VALUE_TYPES = ("u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "f32", "f64")
STORY_TYPES = ("progression", "win_condition", "missable")
GUARDS = ("where", "with", "confirm_where")      # what else has to hold for an unlock to count
MOMENTS = ("increased", "decreased", "changed")
# Folders under the player's own that hold many programs' files, and ones no game has any business in.
SHARED_FOLDERS = {"documents", "desktop", "downloads", "my games", "documents/my games", "saved games", "appdata", "appdata/local",
                  "appdata/locallow", "appdata/roaming", "library", "library/application support", "library/preferences",
                  ".config", ".local", ".local/share", ".steam", ".var", ".var/app", "pfx", "pfx/drive_c", "pfx/drive_c/users",
                  "pfx/drive_c/users/steamuser", "pfx/drive_c/users/steamuser/documents"}
PRIVATE_FOLDERS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", "gcloud", "keychains", "credentials", "mozilla", ".mozilla",
                   "firefox", "chrome", "chromium", "google-chrome", "microsoft", "bravesoftware"}
MALFORMED = (TypeError, KeyError, ValueError, AttributeError, IndexError, RecursionError, ArithmeticError)
SOURCE_FORMATS = ("lines", "ini", "trackmania", "unreal_log", "ddlc_persistent", "oblivion_save")
VAGUE_EXES = ("game.exe", "launcher.exe", "start.exe", "play.exe", "main.exe")
NOT_THE_GAME = re.compile(r"unins|setup|install|redist|vc_?red|dxsetup|directx|crash|report|config|settings|dotnet|"
                          r"physx|oalinst|touchup|cleanup|activation|updater|benchmark", re.I)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower().replace("'", "")).strip("_")[:48].strip("_")


def unique(wanted: str, taken) -> str:
    out, n = wanted or "item", 2
    while out in taken:
        out, n = f"{wanted or 'item'}_{n}", n + 1
    return out


# --------------------------------------------------------------------------
# Starting a set

def installed_games() -> list[dict]:
    """Every installed Steam game: {"appid", "name", "folder"}, by name."""
    out = {}
    for lib in tracker.steam_libraries():
        for f in (lib / "steamapps").glob("appmanifest_*.acf"):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            got = {k: (m.group(1) if (m := re.search(rf'"{k}"\s+"([^"]*)"', text)) else "")
                   for k in ("appid", "name", "installdir")}
            if not got["appid"].isdigit() or re.match(r"Proton|Steam Linux Runtime|Steamworks", got["name"]):
                continue
            folder = lib / "steamapps" / "common" / got["installdir"]
            if got["installdir"] and folder.is_dir():
                out[int(got["appid"])] = {"appid": int(got["appid"]), "name": got["name"], "folder": folder}
    return sorted(out.values(), key=lambda g: g["name"].lower())


def programs(folder: Path) -> list[Path]:
    """The .exe files that could be the game, the biggest first."""
    try:
        found = [p for p in folder.rglob("*") if p.suffix.lower() == ".exe" and p.is_file()
                 and not NOT_THE_GAME.search(p.name)]
    except OSError:
        return []
    return sorted(found, key=lambda p: -p.stat().st_size)


def pointer_size(program: Path) -> int | None:
    """4 for a 32-bit program, 8 for a 64-bit one, None if the file can't tell."""
    try:
        with open(program, "rb") as f:
            head = f.read(64)
            if head[:4] == b"\x7fELF":
                return 4 if head[4] == 1 else 8
            if head[:2] != b"MZ":
                return None
            f.seek(struct.unpack_from("<I", head, 60)[0])
            pe = f.read(6)
    except (OSError, struct.error, IndexError):
        return None
    if pe[:4] != b"PE\0\0" or len(pe) < 6:
        return None
    return {0x14C: 4, 0x8664: 8, 0xAA64: 8}.get(struct.unpack_from("<H", pe, 4)[0])


def version_label(program: str | Path) -> str:
    """How a version of the game is named in the set file, for people: "POP.exe, 3.1 MB, Steam"."""
    p = Path(program)
    shop = "Steam" if "steamapps" in str(p).lower() else "GOG" if "gog" in str(p).lower() else "not from Steam"
    try:
        size = f"{p.stat().st_size / 1e6:.1f} MB"
    except OSError:
        size = "?"
    return f"{p.name}, {size}, {shop}"


def new_set(name: str, program: str, bits: int, appid: int | None, origin: dict) -> dict:
    return {"id": slug(name), "name": name, "dev": True, "set_origin": origin,
            **({"steam_appid": appid} if appid else {}),
            "process": {"names": [program], "pointer_size": bits},
            "fields": {}, "achievements": []}


def load(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("a set file holds one JSON object: { ... }")
    return data


def save(path: Path, game: dict) -> None:
    for a in game.get("achievements", []):
        if a.get("condition") and not a["condition"].get("all_achievements"):
            a["needs"] = tracker._fields_in(a["condition"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tracker.save_set(path, game)


# --------------------------------------------------------------------------
# Rules in words

def explain(cond, game: dict | None = None) -> str:
    """A rule as a sentence: "chapter reaches 2 or more, and difficulty is 3"."""
    if not cond:
        return "no rule yet"
    if cond.get("all_achievements"):
        return "every other achievement is unlocked"
    if "all" in cond:
        return ", and ".join(explain(c, game) for c in cond["all"])
    if "any" in cond:
        return "either " + ", or ".join(explain(c, game) for c in cond["any"])
    if "not" in cond:
        return f"not ({explain(cond['not'], game)})"
    if "exists" in cond:
        return f"the save file \"{cond['exists']}\" exists"
    name, v = cond.get("field"), cond.get("value")
    if "to" in cond:
        return f"{name} changes to {cond['to']}" + (f" from {cond['from']}" if "from" in cond else "")
    if "from" in cond:
        return f"{name} stops being {cond['from']}"
    op = cond.get("op")
    if op == "increased":
        return f"{name} goes up" + (f" by {cond['by']} or more at once" if "by" in cond else "")
    return {"decreased": f"{name} goes down", "changed": f"{name} changes", ">=": f"{name} is {v} or more",
            ">": f"{name} is more than {v}", "<=": f"{name} is {v} or less", "<": f"{name} is less than {v}",
            "==": f"{name} is {v}", "!=": f"{name} isn't {v}", "in": f"{name} is one of {v}"}.get(op, f"{name}: ?")


def sees_change(name: str, game: dict) -> bool:
    """Can a rule look at the moment this value changes? Only for values read from memory, and sums of those: of
    totals, records and save files the tracker only knows what they are now."""
    todo, seen = [name], set()
    while todo:
        n = todo.pop()
        f = game["fields"].get(n) or {}
        if f.get("src") == "sum" and n not in seen:
            todo += f.get("of") or []
        elif f.get("src") not in ("memory", "sum"):
            return False
        seen.add(n)
    return True


def made_from(f: dict) -> list[str]:
    """The other values a value is worked out from, or only counts alongside."""
    out = []
    for part in [f.get("from"), f.get("same"), *(f.get("of") or []), *(f.get("derive") or {}).values()]:
        out += [n for n in (part if isinstance(part, list) else [part]) if isinstance(n, str)]
    return out


def fields_of(ach: dict, game: dict) -> set[str]:
    """Every value an achievement relies on, with those they're made from."""
    out: set[str] = set()
    todo = tracker._fields_in(ach.get("condition")) + [(ach.get(k) or {}).get("field") for k in GUARDS]
    while todo:
        n = todo.pop()
        f = game["fields"].get(n) if isinstance(n, str) else None
        if n not in out and isinstance(f, dict):
            out.add(n)
            todo += made_from(f)
    return out


def used_fields(game: dict) -> set[str]:
    return set().union(*(fields_of(a, game) for a in game["achievements"]))


def rule_hash(ach: dict, game: dict) -> str:
    """Changes when what makes an achievement unlock changes: its rule, what goes with it, or how one of its
    values is read. An old test no longer counts then. Its title and text can change freely."""
    used = {n: {k: v for k, v in game["fields"][n].items() if k not in ("label", "verified", "screen_direction")}
            for n in fields_of(ach, game)}
    parts = [ach.get("condition"), used, ach.get("after") or [], [ach.get(k) for k in GUARDS],
             {f["src"]: (game.get("sources") or {}).get(f["src"]) for f in used.values() if f.get("src") in (game.get("sources") or {})},
             [r for o in ((game.get("layout") or {}).get("objects") or {}).values() for r in o.get("checks") or []
              if set(r.get("fields") or []) & set(used)], game.get("confirm_files")]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


# --------------------------------------------------------------------------
# Checking

def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_rule(cond, game: dict, out: list[str], who: str, depth: int = 0) -> None:
    if not isinstance(cond, dict) or not cond:
        out.append(f"{who}: part of its rule is empty")
        return
    if depth > 8:
        out.append(f"{who}: its rule is nested too deeply")
        return
    if cond.get("all_achievements"):
        return
    for key in ("all", "any"):
        if key in cond:
            if not isinstance(cond[key], list) or not cond[key]:
                out.append(f"{who}: \"{key}\" needs a list of rules")
                return
            for c in cond[key]:
                _check_rule(c, game, out, who, depth + 1)
            return
    if "not" in cond:
        _check_rule(cond["not"], game, out, who, depth + 1)
        return
    if "exists" in cond:
        if cond["exists"] not in (game.get("sources") or {}):
            out.append(f"{who}: its rule names an unknown save file, {cond['exists']}")
        return
    name = cond.get("field")
    if not isinstance(name, str) or not isinstance(cond.get("op", ""), str):
        out.append(f"{who}: its rule isn't written properly")
        return
    if name not in game.get("fields", {}):
        out.append(f"{who}: its rule uses a value that isn't in the set, {name}")
        return
    op = cond.get("op")
    if tracker._is_moment(cond) and not sees_change(name, game):
        out.append(f"{who}: its rule waits for {name} to change, which only works for a value read from the game's memory. "
                   "Compare it with a number instead")
        return
    if "to" in cond or "from" in cond:
        return
    if op in MOMENTS:
        if "by" in cond and not (_is_number(cond["by"]) and cond["by"] > 0):
            out.append(f"{who}: \"by\" must be a number above 0")
    elif op not in tracker.OPS:
        out.append(f"{who}: its rule compares with \"{op}\", which doesn't exist")
    elif "value" not in cond:
        out.append(f"{who}: its rule has nothing to compare {name} with")
    elif op in (">=", "<=", ">", "<") and not _is_number(cond["value"]):
        out.append(f"{who}: its rule needs a number to compare {name} with")


def _met_at_rest(cond) -> bool:
    """Would this be true with every value at 0, as many games leave them before you start playing?"""
    if not isinstance(cond, dict) or "to" in cond or "from" in cond or cond.get("op") in MOMENTS:
        return False
    if "all" in cond:
        return all(_met_at_rest(c) for c in cond["all"])
    if "any" in cond:
        return any(_met_at_rest(c) for c in cond["any"])
    if "field" not in cond:
        return False
    try:
        return bool(tracker.OPS[cond["op"]](0, cond["value"]))
    except (KeyError, TypeError):
        return False


def _outside(path) -> bool:
    """Does this name a file outside the folder it should stay in?"""
    p = str(path)
    return (not p or PureWindowsPath(p).is_absolute() or PurePosixPath(p).is_absolute() or bool(PureWindowsPath(p).anchor)
            or any(s and s != "." and not s.strip(" .") for s in _parts(p)))     # "..", also as Windows reads it: ".. "


def _parts(path: str) -> list[str]:
    return re.split(r"[\\/]", path)


def _own_folder(path: str) -> bool:
    """Is this a folder one game could have for itself, not one that holds everyone's, or private things?"""
    if _outside(path) or "%" in path or "$" in path:             # those would turn into another place
        return False
    parts = [s for s in (s.rstrip(" .").lower() for s in _parts(path)) if s]
    return bool(parts) and "/".join(parts) not in SHARED_FOLDERS and not PRIVATE_FOLDERS & set(parts)


def files_read(game: dict) -> list[str]:
    """The files a set makes the app read, as "file in folder", for people to look over."""
    dirs = game.get("save_dirs") or {}
    folders = [d for v in dirs.values() for d in (v if isinstance(v, list) else [v]) if isinstance(d, str)]
    return [f"{spec.get('file')} in {' or '.join(folders) or '?'}" for spec in (game.get("sources") or {}).values()
            if isinstance(spec, dict)]


def _check_files(game: dict, bad: list[str]) -> None:
    """A set may only read save files, in a folder of the game's own."""
    for name, spec in (game.get("sources") or {}).items():
        if not isinstance(spec, dict) or spec.get("format") not in SOURCE_FORMATS:
            bad.append(f"save file {name}: unknown format")
        elif spec["format"] != "trackmania" and not isinstance(spec.get("file"), str):
            bad.append(f"save file {name}: doesn't say which file")
        elif spec.get("file") is not None and _outside(spec["file"]):
            bad.append(f"save file {name}: must be a file inside the save folder")
    dirs = game.get("save_dirs") or {}
    if not isinstance(dirs, dict):
        bad.append("the save folders aren't written properly")
        return
    for system, folders in dirs.items():
        for d in folders if isinstance(folders, list) else [folders]:
            if system in ("steam_common", "proton_relative"):
                ok = isinstance(folders, str) and _own_folder(d)
            else:                                    # a known place, and a folder of the game's own inside it
                m = re.match(r"(?:%(?:DOCUMENTS|LOCALAPPDATA|APPDATA|USERPROFILE)%|~)[\\/](.+)", str(d))
                ok = isinstance(folders, list) and bool(m) and _own_folder(m.group(1))
            if not ok:
                bad.append(f"save folder {d}: must be a folder of the game's own in Documents, AppData or the home folder")


def _sum_loops(fields: dict) -> list[str]:
    """Sums that end up adding themselves."""
    out = []
    for start, f in fields.items():
        if not isinstance(f, dict) or f.get("src") != "sum":
            continue
        todo, seen = list(f.get("of") or []), set()
        while todo:
            n = todo.pop()
            if n == start:
                out.append(start)
                break
            g = fields.get(n)
            if n not in seen and isinstance(g, dict) and g.get("src") == "sum":
                seen.add(n)
                todo += g.get("of") or []
    return out


def _check_guards(game: dict, bad: list[str]) -> None:
    """The extra checks a set can ask for: see misplaced() in tracker.py."""
    confirm = game.get("confirm_files")
    if confirm and not (isinstance(confirm, dict) and _is_number(confirm.get("hold", 15))):
        bad.append("\"confirm_files\" isn't written properly")
    tools = game.get("cheats")
    if tools and not (isinstance(tools, dict) and isinstance(tools.get("modules"), list)
                      and all(isinstance(m, str) for m in tools["modules"])):
        bad.append("\"cheats\" isn't written properly")
    for a in game["achievements"]:
        for k in GUARDS if isinstance(a, dict) else ():
            g = a.get(k)
            if g and not (isinstance(g, dict) and isinstance(g.get("field"), str) and g["field"] in game["fields"]
                          and (_is_number(g.get("rose_within")) if k == "with" else isinstance(g.get("in"), list))):
                bad.append(f"\"{a.get('title') or a.get('id')}\": its \"{k}\" isn't written properly")


def _check_fields(game: dict, bad: list[str]) -> None:
    fields = game["fields"]
    for name, f in fields.items():
        who = f"value {name}"
        if not isinstance(f, dict):
            bad.append(f"{who}: isn't filled in")
            continue
        src = f.get("src")
        if "address_file" in f:
            bad.append(f"{who}: \"address_file\" is only for the demo game")
        if src == "memory":
            if "derive" not in f and not any(k in f for k in tracker.ENGINE_KEYS):
                if f.get("type", "u32") not in VALUE_TYPES:
                    bad.append(f"{who}: unknown type {f.get('type')}")
                for route in [f, *(f.get("alternates") or [])]:
                    if route.get("offsets") and not route.get("module"):
                        bad.append(f"{who}: a route doesn't say which program it starts from")
                    try:
                        [tracker.parse_int(o) for o in route.get("offsets") or []]
                    except (TypeError, ValueError, OverflowError):
                        bad.append(f"{who}: a route has an offset that isn't a number")
        elif src == "counter":
            named = f.get("from")
            for n in named if isinstance(named, list) else [named] if named is not None else []:
                if n not in fields:
                    bad.append(f"{who}: counts a value that isn't in the set, {n}")
            if isinstance(named, list) and f.get("mode") != "distinct":
                bad.append(f"{who}: can only count one value")
            if "source" in f and "key" not in f:
                bad.append(f"{who}: doesn't say what it reads in the file")
            if f.get("same") is not None and (not isinstance(f["same"], str) or f["same"] not in fields):
                bad.append(f"{who}: \"same\" names a value that isn't in the set")
            if named is None and "source" not in f:
                bad.append(f"{who}: doesn't say what it counts")
        elif src == "sum":
            for n in f.get("of") or [None]:
                if n not in fields:
                    bad.append(f"{who}: adds up a value that isn't in the set, {n}")
        elif src not in (game.get("sources") or {}):
            bad.append(f"{who}: read from an unknown place, {src}")
        elif "key" not in f:
            bad.append(f"{who}: doesn't say what it reads in the file")
    bad += [f"value {n}: adds itself up" for n in _sum_loops(fields)]


def check(game: dict, file_name: str | None = None) -> tuple[list[str], list[str]]:
    """(problems, advice). A set with problems can't be sent; advice is for the maker to judge."""
    bad: list[str] = []
    tips: list[str] = []
    try:
        _check(game, file_name, bad, tips)
    except MALFORMED as e:                 # a list where a name goes, and so on: what was found before it still shows
        bad.append(f"part of the file isn't written the way a set is ({type(e).__name__}: {e})")
    return bad, tips


def unusable(game: dict) -> str | None:
    """Why the set maker can't open this set, e.g. one edited by hand. None if it can."""
    try:
        names = game["process"]["names"] if isinstance(game.get("process"), dict) and "names" in game["process"] else None
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
            return "it doesn't name the game's program (its .exe)"
        for n, f in game["fields"].items():
            if not isinstance(f, dict) or not isinstance(f.get("src"), str):
                return f"value {n} isn't filled in"
        for i, a in enumerate(game["achievements"], 1):
            if not isinstance(a, dict) or not all(isinstance(a.get(k), str) for k in ("id", "title", "description")):
                return f"achievement {i} has no id, title or description"
            explain(a.get("condition"))
            rule_hash(a, game)
        files_read(game)
    except MALFORMED as e:
        return f"part of it isn't written the way a set is ({type(e).__name__}: {e})"
    return None


def _check(game: dict, file_name: str | None, bad: list[str], tips: list[str]) -> None:
    gid = game.get("id")
    if not isinstance(gid, str) or not ID.match(gid):
        bad.append("the set's id must be lowercase letters, numbers and _ only")
    elif file_name and file_name != f"{gid}.json":
        bad.append(f"the file should be called {gid}.json, like the set's id")
    if not str(game.get("name") or "").strip():
        bad.append("the set has no game name")
    if (p := set_origin.problem(game.get("set_origin"))):
        bad.append(f"where the achievements come from: {p}")
    if not isinstance(game.get("steam_appid"), int):
        tips.append("no Steam app id: fine if the game isn't on Steam")
    proc = game.get("process") or {}
    names = proc.get("names") or []
    if not names or not all(isinstance(n, str) and n and not _outside(n) and not re.search(r"[\\/]", n) for n in names):
        bad.append("the set doesn't name the game's program (its .exe)")
    elif any(n.lower() in VAGUE_EXES for n in names):
        tips.append(f"{names[0]} is a name many games use: the app could mistake another game for this one")
    if names and proc.get("pointer_size", 8) not in (4, 8):
        bad.append("the game must be 32-bit (4) or 64-bit (8)")
    versions = proc.get("versions")
    if versions is not None and (not isinstance(versions, dict)
                                 or not all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in versions)):
        bad.append("the tested versions of the game aren't written properly")
        versions = None
    for k in ("fields", "achievements"):
        if not isinstance(game.get(k), dict if k == "fields" else list):
            bad.append(f"the set has no \"{k}\"")
            return
    _check_files(game, bad)
    if files_read(game):
        tips.append(f"it reads files, which should all be the game's own: {', '.join(files_read(game))}")
    for spec in ((game.get("layout") or {}).get("objects") or {}).values():
        for rule in spec.get("checks") or []:
            try:
                for n in sorted(safe_expr.names(rule.get("expr")) - (set(rule.get("fields") or []) & set(spec.get("fields") or {}))):
                    bad.append(f"layout: the formula {rule['expr']!r} uses {n}, which isn't one of its values")
            except (safe_expr.UnsafeExpression, TypeError) as e:
                bad.append(f"layout: the formula {rule.get('expr')!r} {e}")
    _check_fields(game, bad)
    _check_guards(game, bad)

    achs = [a for a in game["achievements"] if isinstance(a, dict)]
    if len(achs) != len(game["achievements"]):
        bad.append("an achievement isn't filled in")
    if not achs:
        bad.append("the set has no achievements yet")
    groups = {g.get("id") for g in game.get("groups") or []} | {"base"}
    ids: set[str] = set()
    titles: set[str] = set()
    rules: dict[str, str] = {}
    for a in achs:
        title = str(a.get("title") or "").strip()
        who = f"\"{title}\"" if title else f"achievement {a.get('id')}"
        aid, broken = a.get("id"), False
        if not isinstance(aid, str) or not ID.match(aid):
            bad.append(f"{who}: its id must be lowercase letters, numbers and _ only")
            continue
        if aid in ids:
            bad.append(f"{who}: the id {aid} is used twice")
        ids.add(aid)
        if aid.startswith("test_"):
            bad.append(f"{who}: test achievements have to go before sending")
        if not title:
            bad.append(f"{who}: has no title")
        elif title.lower() in titles:
            tips.append(f"{who}: another achievement has the same title")
        titles.add(title.lower())
        if not str(a.get("description") or "").strip():
            bad.append(f"{who}: has no description")
        if a.get("condition") and not isinstance(a["condition"], dict):
            bad.append(f"{who}: its rule isn't written properly")
            a = {**a, "condition": None}
            broken = True
        master = bool((a.get("condition") or {}).get("all_achievements"))
        if not master and a.get("tier") not in ("silver", "gold", "diamond") and not a.get("grade"):
            bad.append(f"{who}: needs a tier: silver, gold or diamond")
        if a.get("type") is not None and a["type"] not in STORY_TYPES:
            bad.append(f"{who}: unknown type {a['type']}")
        if (t := tags.unknown(a)):
            bad.append(f"{who}: unknown tag {', '.join(map(str, t))}")
        if (a.get("group") or "base") not in groups:
            bad.append(f"{who}: is in a group the set doesn't have, {a['group']}")
        if not a.get("condition"):
            if not broken:
                bad.append(f"{who}: has no rule yet")
            continue
        before = len(bad)
        _check_rule(a["condition"], game, bad, who)
        if len(bad) > before or master:
            continue
        if _met_at_rest(a["condition"]):
            tips.append(f"{who}: its rule is already true when every value is 0 ({explain(a['condition'])}), so it may "
                        "unlock in the menu")
        text = json.dumps(a["condition"], sort_keys=True)
        if text in rules:
            tips.append(f"{who}: has the same rule as \"{rules[text]}\", so both unlock together")
        rules[text] = title
    sound = not any(a.get("condition") and not isinstance(a["condition"], dict) for a in achs) and len(achs) == len(game["achievements"])
    if sound and sum(1 for a in achs if (a.get("condition") or {}).get("all_achievements")
           and (a.get("group") or "base") == "base") > 1:
        bad.append("there can only be one Master")
    if sound and all(isinstance(a.get("id"), str) for a in achs):
        by_id = {a["id"]: str(a.get("title") or a["id"]) for a in achs}
        bad += [re.sub(r"^(\w+):", lambda m: f"\"{by_id.get(m.group(1), m.group(1))}\":", p) for p in order.problems(game)]
    if achs and not any(a.get("type") == "win_condition" for a in achs):
        tips.append("no achievement marks finishing the game, so nobody can reach Beaten")

    if not bad:
        used = used_fields(game)
        for n in sorted(used):
            f = game["fields"][n]
            if f.get("src") == "memory" and not tracker._has_route(f):
                bad.append(f"value {n}: hasn't been found in the game yet")
            elif f.get("offsets") and not f.get("verified"):
                tips.append(f"value {n}: hasn't passed the restart test")
        pinned = (game.get("gamemaker") or {}).get("versions")        # GameMaker sets name their versions by data.win
        if not versions and any((game["fields"][n].get("offsets") and not game["fields"][n].get("only_versions"))
                                or ("sigscan" in game["fields"][n] and not pinned) for n in used):
            bad.append("the set doesn't say which version of the game it works on: test it live once, and it's added")
        for n in sorted(set(game["fields"]) - used):
            tips.append(f"value {n}: no achievement uses it")


# --------------------------------------------------------------------------
# Packing

def pack(path: Path, reports: list[Path], out: Path) -> Path:
    """One .zip to send: the set file and its test reports. The set must pass check()."""
    game = load(path)
    problems = check(game, path.name)[0]
    if problems:
        raise ValueError(problems[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(path, path.name)
        for r in reports:
            z.write(r, f"reports/{r.name}")
    return out
