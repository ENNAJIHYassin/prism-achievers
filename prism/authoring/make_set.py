# SPDX-License-Identifier: GPL-3.0-or-later
"""The set maker: a guided way to make an achievement set for a game you own.

    python -m prism make-set                    the menu (Windows: scripts\\make_set.bat)
    python -m prism make-set --check FILE       only check a set file, e.g. one someone sent

It walks through everything a set needs: the game, the achievements, the values in the game's memory their
rules look at, testing live while playing, and packing the result to send. It only reads the game.

Your sets live in your own folder, never in this project: Documents/Prism Achievers sets (or PRISM_MY_SETS).
Test unlocks stay in there too: they're never uploaded and don't touch the app's own unlocks.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

from prism import paths as where
from prism.authoring import report, setfile
from prism.core import memreader, set_origin, tracker

TIERS = {"1": "silver", "2": "gold", "3": "diamond"}


class Back(Exception):
    """The maker pressed Enter on an empty question: back to the menu before."""


# --------------------------------------------------------------------------
# The maker's folder

def my_folder() -> Path:
    env = os.environ.get("PRISM_MY_SETS")
    return Path(env) if env else tracker.documents_dir() / "Prism Achievers sets"


@contextlib.contextmanager
def workshop(folder: Path):
    """While making sets, the tracker works in the maker's folder: its sets, its logs, its own test unlocks."""
    tests = folder / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    before = tracker.GAMES_DIR, tracker.data_dir, where.WORK
    tracker.GAMES_DIR, tracker.data_dir, where.WORK = folder, lambda: tests, folder / "logs"
    try:
        yield folder
    finally:
        tracker.GAMES_DIR, tracker.data_dir, where.WORK = before


class NoUploads:
    """Stands in for the app's sync: a test never leaves this PC."""

    def add_trail(self, *_a):
        pass

    def poke(self):
        pass


# --------------------------------------------------------------------------
# Asking

def ask(question: str, default: str | None = None, required: bool = True) -> str:
    while True:
        got = tracker.ask(f"{question}{f' [{default}]' if default else ''}: ")
        if got:
            return got
        if default is not None:
            return default
        if not required:
            return ""
        raise Back


def yes(question: str, default: bool = False) -> bool:
    got = tracker.ask(f"{question} ({'Y/n' if default else 'y/N'}): ").lower()
    return default if not got else got.startswith("y")


def choose(title: str, options: list, back: str | None = "Back") -> int:
    """A numbered list; the index picked. Enter (or 0) raises Back."""
    print(f"\n{title}")
    for i, o in enumerate(options, 1):
        print(f"  {i}. {o}")
    if back:
        print(f"  Enter: {back}")
    while True:
        got = tracker.ask("> ")
        if not got or got == "0":
            raise Back
        if got.isdigit() and 1 <= int(got) <= len(options):
            return int(got) - 1
        print(f"  Type a number from 1 to {len(options)}.")


def ask_number(question: str):
    while True:
        got = ask(question).replace(",", "")
        try:
            v = float(got)
        except ValueError:
            v = float("nan")
        if v == v and abs(v) != float("inf"):
            return int(v) if v.is_integer() else v
        print("  Type a number.")


# --------------------------------------------------------------------------
# A new set

def _pick_program(folder: Path | None) -> tuple[str, int | None] | None:
    """The game's real program. A running one wins: many games start through a launcher."""
    print("\nNow start the game, and go past any launcher until you're in the game itself.")
    print("(Not able to start it now? Just press Enter, and pick from the files.)")
    tracker.ask("Press Enter when the game is running... ")
    found = setfile.programs(folder) if folder else []
    running = set(memreader.process_names())
    live = [p for p in found if p.name.lower() in running]
    options = live or found
    if len(live) == 1:
        print(f"Found it running: {live[0].name}")
        return live[0].name, setfile.pointer_size(live[0])
    if options:
        labels = [f"{p.name}  ({p.stat().st_size / 1e6:.1f} MB)" for p in options[:12]] + ["Another name (I'll type it)"]
        i = choose("Which one is the game?", labels)
        if i < len(labels) - 1:
            return options[i].name, setfile.pointer_size(options[i])
    name = ask("The name of the game's program, as Task Manager shows it (e.g. game.exe)")
    return Path(name.replace("\\", "/")).name, None


def _pick_origin() -> dict:
    i = choose("Where do the achievements come from?",
               ["They're new, made for this set", "The game's console version (its trophies or achievements)",
                "The game's remake or remaster on Steam"])
    if i == 0:
        return {"kind": "original"}
    if i == 1:
        p = choose("Which console's list?", list(set_origin.PLATFORMS))
        return {"kind": "ported", "platform": set_origin.PLATFORMS[p]}
    r = choose("Which one?", list(set_origin.ADAPTED_FROM))
    return {"kind": "adapted", "from": set_origin.ADAPTED_FROM[r]}


def new_set(folder: Path) -> Path:
    games = setfile.installed_games()
    game = None
    if games:
        print("\nWhich game? Type part of its name (your installed Steam games), or * if it isn't on Steam.")
        while game is None:
            got = ask("Game")
            if got == "*":
                break
            hits = [g for g in games if got.lower() in g["name"].lower()]
            if not hits:
                print("  No installed game has that in its name.")
                continue
            try:
                game = hits[0] if len(hits) == 1 else hits[choose("Which one?", [g["name"] for g in hits[:20]])]
            except Back:
                continue
    name = ask("The game's name, as players know it", game["name"] if game else None)
    if game:
        for f in where.SETS_DIR.glob("*.json"):
            with contextlib.suppress(OSError, ValueError):
                if setfile.load(f).get("steam_appid") == game["appid"] and not yes(
                        f"There's already a set for {name}. Make another one anyway?"):
                    raise Back
    program, bits = _pick_program(game["folder"] if game else None)
    if bits is None:
        bits = 4 if choose("Is it a 32-bit or a 64-bit game? (Task Manager says \"32 bit\" next to 32-bit ones)",
                           ["32-bit (most games before about 2012)", "64-bit"]) == 0 else 8
    data = setfile.new_set(name, program, bits, game["appid"] if game else None, _pick_origin())
    data["id"] = setfile.unique(data["id"], {p.stem for p in folder.glob("*.json")})
    path = folder / f"{data['id']}.json"
    setfile.save(path, data)
    print(f"\nCreated {path}")
    print(f"  {name}: {program}, {bits * 8}-bit")
    return path


def bring_in(folder: Path) -> Path:
    src = Path(ask("Drag the set file (.json) into this window, or type where it is").strip('"\' '))
    try:
        data = setfile.load(src)
    except (OSError, ValueError) as e:
        print(f"  Can't read it: {e}")
        raise Back from None
    data.setdefault("fields", {})
    data.setdefault("achievements", [])
    for a in data["achievements"] if isinstance(data["achievements"], list) else []:
        if isinstance(a, dict):
            a.setdefault("description", "")
    if (why := setfile.unusable(data)):
        print(f"  This set can't be opened: {why}.")
        raise Back
    if setfile.files_read(data):
        print("  This set also reads these files, and what it finds goes into your test reports:")
        for line in setfile.files_read(data):
            print(f"    {line}")
        if not yes("  Are they all the game's own saves? Bring the set in"):
            raise Back
    data["id"] = setfile.unique(setfile.slug(str(data.get("id") or data.get("name") or src.stem)),
                                {p.stem for p in folder.glob("*.json")})
    path = folder / f"{data['id']}.json"
    setfile.save(path, data)
    print(f"  Copied to {path}. The original stays as it was.")
    return path


# --------------------------------------------------------------------------
# Values

def _value_line(name: str, f: dict) -> str:
    if f.get("src") == "counter":
        state = f"adds up every rise of {f.get('from')}" if f.get("mode") != "max" else f"the highest {f.get('from')} ever"
    elif f.get("src") != "memory":
        state = "from a save file" if f.get("src") != "sum" else "a sum"
    elif not tracker._has_route(f):
        state = "NOT FOUND YET"
    else:
        state = "found" if f.get("verified") else "found, but the restart test isn't done"
    return f"{name:<22} {state:<34} {f.get('label', '')}".rstrip()


def add_value(path: Path) -> str:
    data = setfile.load(path)
    print("\nA value is something the game keeps track of: the chapter, your money, your kills, your health.")
    label = ask("What is it? (e.g. enemies killed in this mission)")
    name = setfile.unique(setfile.slug(ask("A short name for it", setfile.slug(label)[:24].strip("_") or "value")),
                          data["fields"])
    plain = [n for n, f in data["fields"].items() if f.get("src") == "memory"]
    kinds = ["A number the game holds, to be found in its memory"]
    if plain:
        kinds += ["A total: adds up another value every time it rises (e.g. all kills, when the game starts over each level)",
                  "A record: the highest another value has ever been"]
    k = choose("What kind of value?", kinds)
    if k == 0:
        t = choose("How does the game show it?", ["A whole number (most values)", "A bar or a number with decimals (often health)",
                                                  "On or off (a door opened, a boss beaten)"])
        data["fields"][name] = {"src": "memory", "module": data["process"]["names"][0], "offsets": None,
                                "type": ("i32", "f32", "u8")[t], "verified": False, "label": label}
    else:
        base = plain[choose("Of which value?", plain)]
        data["fields"][name] = {"src": "counter", "from": base, "label": label, "verified": True,
                                **({"mode": "max"} if k == 2 else {})}
    setfile.save(path, data)
    print(f"  Added {name}.")
    return name


def find_value(path: Path, name: str) -> None:
    from prism.authoring import hunter
    data = setfile.load(path)
    f = data["fields"][name]
    try:
        hunter.require_numpy()
    except SystemExit as e:
        print(e)
        return
    print(f"\nLet's find \"{f.get('label') or name}\" in the game.")
    print("Tip: play in a window (or on a second screen), so you can go back and forth to this one.")
    print("Tip: if nothing is found, the game may store it another way. Change its type and try again.")
    args = argparse.Namespace(game=path.stem, field=name, type=None, validate=False, address=None, save_dir=None)
    progress = where.WORK / "hunts" / f"{path.stem}.{name}.progress.json"
    if progress.exists() and not tracker._has_route(f) and yes("You already found candidates for it. Go straight to the restart test?", True):
        args.validate = True
    if _run(tracker.cmd_hunt, args):
        _note_version(path)


def _program_of(proc, game: dict) -> str | None:
    try:
        return tracker.running_program(proc, game["process"]["names"])
    except (OSError, memreader.ProcessGone):
        return None


def _program_now(game: dict) -> str | None:
    """The running game's program, or None."""
    names, proc = game["process"]["names"], None
    try:
        pid = memreader.find_process(names)
        if not pid:
            return None
        proc = memreader.open_process(pid, int(game["process"].get("pointer_size", 8)))
        return tracker.running_program(proc, names)
    except (OSError, PermissionError, memreader.ProcessGone):
        return None
    finally:
        if proc:
            proc.close()


def _note_version(path: Path) -> None:
    """The first value found says which version of the game the set is for. On another one, only a live test adds it."""
    data = setfile.load(path)
    program = _program_now(data)
    mark = tracker.program_fingerprint(program)
    if not mark:
        return
    versions = data["process"].setdefault("versions", {})
    if not versions:
        versions[mark] = setfile.version_label(program)
        setfile.save(path, data)
        print(f"  This set is for this version of the game: {versions[mark]}.")
    elif mark not in versions:
        print("  Careful: this is another version of the game than the one the set was made with. Test it live here to add it.")


def _on_any_version(game: dict) -> dict:
    """The set maker reads whatever version is running: testing on a new one is how it gets added."""
    return {**game, "process": {k: v for k, v in game["process"].items() if k != "versions"}}


def _run(command, args) -> bool:
    """One of the tracker's own tools: it may stop itself, or be stopped with Ctrl+C, and the menu goes on.
    True if it did what it was asked to."""
    out, err = sys.stdout, sys.stderr
    try:
        return bool(command(args))
    except SystemExit as e:
        if e.code and not isinstance(e.code, int):
            print(e.code)
    except KeyboardInterrupt:
        print("\nStopped.")
    except (memreader.ProcessGone, PermissionError, OSError) as e:
        print(f"\nThe game closed, or couldn't be read: {e}")
    finally:
        sys.stdout, sys.stderr = out, err
        tracker._LOG_FILE = None
    return False


def values_menu(path: Path) -> None:
    while True:
        data = setfile.load(path)
        names = list(data["fields"])
        layout = bool(data.get("layout"))
        extra = ["+ Add a value", "See your values live, while you play"] + (["Find them all from the set's layout"] if layout else [])
        try:
            i = choose("Values in the game", [_value_line(n, data["fields"][n]) for n in names] + extra, "Back to the set")
        except Back:
            return
        try:
            if i == len(names):
                name = add_value(path)
                if setfile.load(path)["fields"][name]["src"] == "memory" and yes("Find it in the game now?", True):
                    find_value(path, name)
            elif i == len(names) + 1:
                live_values(path)
            elif i == len(names) + 2:
                if _run(tracker.cmd_locate, argparse.Namespace(game=path.stem, save_dir=None)):
                    _note_version(path)
            else:
                one_value(path, names[i])
        except Back:
            continue


def one_value(path: Path, name: str) -> None:
    data = setfile.load(path)
    f = data["fields"][name]
    memory = f.get("src") == "memory"
    users = [a["title"] for a in data["achievements"] if name in setfile.fields_of(a, data)]
    users += [n for n, o in data["fields"].items() if n != name and name in setfile.made_from(o)]
    options = (["Find it in the game" if not tracker._has_route(f) else "Find it again", "Change how it's stored"] if memory else []) + ["Remove it"]
    i = choose(_value_line(name, f), options)
    if memory and i == 0:
        find_value(path, name)
    elif memory and i == 1:
        kinds = [("i32", "whole number (most values)"), ("f32", "number with decimals"), ("u8", "tiny number, 0 to 255 (on/off)"),
                 ("u16", "small number, 0 to 65535"), ("f64", "decimals, double size"), ("u32", "whole number, never below 0")]
        t = kinds[choose(f"Now: {f.get('type')}. Stored as:", [f"{a}: {b}" for a, b in kinds])][0]
        if t != f.get("type"):
            for k in ("alternates", "screen_direction"):
                f.pop(k, None)
            f.update(type=t, offsets=None, verified=False)
            setfile.save(path, data)
            for kind in ("candidates", "progress"):
                (where.WORK / "hunts" / f"{path.stem}.{name}.{kind}.json").unlink(missing_ok=True)
            print("  Changed. It has to be found again.")
    elif users:
        print(f"  Still used by: {', '.join(users)}. Change those first.")
    elif yes(f"Remove {name}?"):
        del data["fields"][name]
        setfile.save(path, data)


def live_values(path: Path) -> None:
    """Every value as it changes, to see that each one follows the game."""
    game = _on_any_version(tracker.load_game(path.stem))
    if not any(tracker._has_route(f) for f in game["fields"].values() if f.get("src") == "memory"):
        print("  No value has been found yet.")
        return
    print("\nPlay, and watch the values change. Ctrl+C to stop.")
    live, last = tracker.LiveGame(game), {}
    try:
        while True:
            with contextlib.suppress(PermissionError):
                live.try_attach()
            vals = live.read_fields() or {}
            for n, v in vals.items():
                v = round(v, 3) if isinstance(v, float) else v
                if n not in last or last[n] != v:
                    print(f"  {time.strftime('%H:%M:%S')}  {n:<22} {last.get(n, '')!s:>10} -> {'can’t be read now' if v is None else v}")
                    last[n] = v
            time.sleep(tracker.POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        live.detach("stopped looking")


# --------------------------------------------------------------------------
# Achievements

def make_rule(path: Path) -> dict:
    parts = []
    while True:
        data = setfile.load(path)
        names = list(data["fields"])
        i = choose("Which value does it look at?", [_value_line(n, data["fields"][n]) for n in names] + ["+ A new value"])
        name = names[i] if i < len(names) else add_value(path)
        kinds = [(0, "reaches a number, or more"), (1, "changes to an exact number (at that moment)"),
                 (2, "goes up by some amount at once"), (3, "goes down"),
                 (4, "is exactly a number (goes well with another condition)"),
                 (5, "is a number or less (goes well with another condition)")]
        if not setfile.sees_change(name, setfile.load(path)):              # a total, a record, a save file
            kinds = [k for k in kinds if k[0] not in (1, 2, 3)]
        k = kinds[choose(f"The achievement unlocks when {name}...", [text for _, text in kinds])][0]
        if k == 0:
            parts.append({"field": name, "op": ">=", "value": ask_number("Which number")})
        elif k == 1:
            parts.append({"field": name, "to": ask_number("Which number")})
        elif k == 2:
            while (by := ask_number("By how much, at least")) <= 0:
                print("  Type a number above 0.")
            parts.append({"field": name, "op": "increased", "by": by})
        elif k == 3:
            parts.append({"field": name, "op": "decreased"})
        else:
            parts.append({"field": name, "op": "==" if k == 4 else "<=", "value": ask_number("Which number")})
        print(f"\n  Unlocks when: {setfile.explain({'all': parts})}")
        if not yes("Add another condition that must be true at the same moment?"):
            return parts[0] if len(parts) == 1 else {"all": parts}


def _pick_tier() -> str:
    print("\nHow hard is it?  1. Silver (most achievements)   2. Gold (takes some effort)   3. Diamond (really hard)")
    while (got := ask("Tier", "1")) not in TIERS:
        print("  Type 1, 2 or 3.")
    return TIERS[got]


def _story(data: dict, ach: dict) -> None:
    others = [a for a in data["achievements"] if a is not ach and a.get("type") in ("progression", "win_condition")]
    k = choose("Is it part of the main story?", ["No", "Yes, everyone gets it by playing the story", "Yes, and it means finishing the game",
                                                 "No, and it can be missed for good"], "No")
    ach.pop("type", None)
    ach.pop("after", None)
    if k == 3:
        ach["type"] = "missable"
    elif k in (1, 2):
        ach["type"] = "progression" if k == 1 else "win_condition"
        ach["after"] = []
        if others:
            with contextlib.suppress(Back):
                before = choose("Which one always comes right before it in the game?",
                                [a["title"] for a in others], "None: it's the first")
                ach["after"] = [others[before]["id"]]


def add_achievement(path: Path) -> None:
    data = setfile.load(path)
    title = ask("\nIts title")
    ach = {"id": setfile.unique(setfile.slug(title), {a["id"] for a in data["achievements"]}), "title": title,
           "description": ask("What the player has to do"), "tier": _pick_tier()}
    with contextlib.suppress(Back):
        _story(data, ach)
    data["achievements"].append(ach)
    setfile.save(path, data)
    print(f"  Added \"{title}\".")
    if yes("Write its rule now?", True):
        set_rule(path, ach["id"])


def add_list(path: Path) -> None:
    print("\nPaste or type one achievement per line:  Title | What to do | silver, gold or diamond")
    print("An empty line ends the list. Rules come later, one by one.")
    data, added = setfile.load(path), 0
    while (line := tracker.ask("")):
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            print("  Skipped: needs at least  Title | What to do")
            continue
        tier = parts[2].lower() if len(parts) > 2 else "silver"
        if tier not in TIERS.values():
            print(f"  \"{parts[0]}\": no tier called {tier}, so it's silver for now")
            tier = "silver"
        data["achievements"].append({"id": setfile.unique(setfile.slug(parts[0]), {a["id"] for a in data["achievements"]}),
                                     "title": parts[0], "description": parts[1], "tier": tier})
        added += 1
    setfile.save(path, data)
    print(f"  Added {added}.")


def set_rule(path: Path, aid: str) -> None:
    try:
        cond = make_rule(path)
    except Back:
        print("  No rule written.")
        return
    data = setfile.load(path)
    ach = next(a for a in data["achievements"] if a["id"] == aid)
    ach["condition"] = cond
    setfile.save(path, data)
    print(f"  Saved: \"{ach['title']}\" unlocks when {setfile.explain(cond)}.")
    todo = [n for n in sorted(setfile.used_fields({**data, "achievements": [ach]}))
            if data["fields"][n].get("src") == "memory" and not tracker._has_route(data["fields"][n])]
    if todo:
        print(f"  Still to find in the game: {', '.join(todo)}. That's under Values, in the set's menu.")


def _tested(path: Path, data: dict) -> dict[str, bool]:
    return report.tested(data, [d for _, d in report.load_all(path.parent / "reports", path.stem)])


def achievements_menu(path: Path) -> None:
    while True:
        data = setfile.load(path)
        achs, done = data["achievements"], _tested(path, data)
        lines = [f"{'tested ' if done.get(a['id']) else '       '} {a['title']}  ({a.get('tier', '?')}): "
                 f"{setfile.explain(a.get('condition'))}" for a in achs]
        try:
            i = choose("Achievements  (a Master for unlocking them all is added by itself)",
                       lines + ["+ Add an achievement", "+ Add a whole list"], "Back to the set")
        except Back:
            return
        try:
            if i == len(achs):
                add_achievement(path)
            elif i == len(achs) + 1:
                add_list(path)
            else:
                one_achievement(path, achs[i]["id"])
        except Back:
            continue


def one_achievement(path: Path, aid: str) -> None:
    data = setfile.load(path)
    a = next(x for x in data["achievements"] if x["id"] == aid)
    i = choose(f"{a['title']}: {a['description']}\n  Unlocks when: {setfile.explain(a.get('condition'))}",
               ["Write its rule" if not a.get("condition") else "Write a new rule", "Change its title or text", "Change its tier",
                "Story, or can be missed", "Remove it"])
    if i == 0:
        set_rule(path, aid)
        return
    if i == 1:
        a["title"] = ask("Title", a["title"])
        a["description"] = ask("What the player has to do", a["description"])
    elif i == 2:
        a["tier"] = _pick_tier()
    elif i == 3:
        _story(data, a)
    elif yes(f"Remove \"{a['title']}\"?"):
        data["achievements"].remove(a)
        for o in data["achievements"]:
            if aid in (o.get("after") or []):
                o["after"] = [x for x in o["after"] if x != aid] + [x for x in a.get("after") or [] if x not in o["after"]]
    setfile.save(path, data)


# --------------------------------------------------------------------------
# Testing, checking, sending

def test_live(path: Path) -> None:
    file_now = tracker.program_fingerprint(path)
    raw = setfile.load(path)
    if not any(a.get("condition") for a in raw["achievements"]):
        print("  No achievement has a rule yet.")
        return
    if (unruled := [a["title"] for a in raw["achievements"] if not a.get("condition")]):
        print(f"  Without a rule yet, so they can't unlock in this test ({len(unruled)}): {', '.join(unruled[:10])}"
              + ("..." if len(unruled) > 10 else ""))
    outside: list[str] = []
    setfile._check_files(raw, outside)
    if outside:
        print("  This set would read files it shouldn't, so it can't be tested:")
        print("\n".join(f"    {p}" for p in outside))
        return
    game = _on_any_version(tracker.load_game(path.stem))
    if not tracker.LiveGame(game).enabled and not game.get("sources"):
        print("  The set has no values to read yet.")
        return
    if tracker.load_unlocks(path.stem) and yes("Forget what earlier tests unlocked, and start clean?", True):
        for f in (tracker.unlocks_path(path.stem), tracker.counters_path(path.stem), tracker.playthrough_path(path.stem)):
            f.unlink(missing_ok=True)
    for seen in (tracker._SEEN_UNMET, tracker._ARMED):                    # each test starts from what it sees itself
        seen.pop(path.stem, None)
    print("\nPlay, and earn the achievements. They pop up as they would for players.")
    print("What's already done when the game starts or a save loads counts as \"imported\", not as tested: do it again live.")
    print("Close the game to finish, or press Ctrl+C here.\n")
    rec = report.Recorder(game, path, path.parent / "reports")
    if rec.data["set_sha256"] != file_now:
        print("  The set was changed just now. Start the test again.")
        return
    look = 0.0

    def watch(st, got, unlocks):
        nonlocal look
        if not rec.data["program"] and time.monotonic() >= look:
            look = time.monotonic() + tracker.PROCESS_SCAN_SECONDS
            rec.set_program(_program_of(st.proc, game) if st.proc else _program_now(game))
        rec(st, got, unlocks)
    try:
        tracker.run_tracker(game, None, notify_user=True, until_closed=True, uploader=NoUploads(), observer=watch)
    except KeyboardInterrupt:
        print("\nStopped.")
    whole, data = rec.finish(), rec.saved()
    if not data:
        print("Nothing was seen of the game, so there's no report." if not rec.worth_keeping()
              else "There's no report of this test, so it doesn't count. Free some space, then test again from a clean start.")
        return
    if not whole:
        print("The end of this test couldn't be saved. What was saved before that still counts. Free some space before the next one.")
    never = [n for n, v in data["values"].items() if not v["seen"]]
    live = sum(1 for u in data["unlocks"] if u["live"])
    print(f"\nTest report saved: reports/{rec.path.name}")
    print(f"  {data['seconds'] / 60:.0f} minutes, {live} achievement(s) unlocked live.")
    if never:
        print(f"  Never seen this time: {', '.join(never)}")
    if live:
        _add_version(path, data)
    done = _tested(path, setfile.load(path))              # with the version just added
    print(f"  Tested so far: {sum(done.values())} of {len(done)}.")


def _add_version(path: Path, tested: dict) -> None:
    """After a test where something unlocked live: does the set list this version of the game?"""
    same = tested["set_sha256"] == tracker.program_fingerprint(path)      # before reading it: see the check after the question
    data, program = setfile.load(path), tested.get("program") or {}
    versions, mark = data["process"].get("versions") or {}, program.get("sha256")
    if not mark or mark in versions:
        return
    if not same:
        print("  The set changed during the test, so this version of the game isn't added. Test it again.")
        return
    if versions and not yes(f"This is a version of the game the set doesn't list yet ({program['version']}).\n"
                            "Did everything behave as it should? Add it to the set"):
        return
    if tested["set_sha256"] != tracker.program_fingerprint(path):         # edited while the question was open
        print("  The set changed meanwhile, so this version of the game isn't added. Test it again.")
        return
    data["process"]["versions"] = {**versions, mark: program["version"]}
    setfile.save(path, data)
    print(f"  Added this version of the game to the set: {program['version']}.")


def show_check(path: Path) -> bool:
    try:
        data = setfile.load(path)
    except (OSError, ValueError) as e:
        print(f"  Can't read {path.name}: {e}")
        return False
    bad, tips = setfile.check(data, path.name)
    achs, vals = (len(v) if isinstance(v, (list, dict)) else 0 for v in (data.get("achievements"), data.get("fields")))
    print(f"\n{data.get('name') or path.stem}: achievements: {achs}, values: {vals}")
    for p in bad:
        print(f"  PROBLEM  {p}")
    for t in tips:
        print(f"  advice   {t}")
    print("  No problems found." if not bad else f"  {len(bad)} problem(s) to fix.")
    return not bad


def pack(path: Path) -> None:
    if not show_check(path):
        print("  Fix the problems first, then pack it.")
        return
    reports = report.load_all(path.parent / "reports", path.stem)
    data = setfile.load(path)
    untested = [a["title"] for a in data["achievements"] if _tested(path, data).get(a["id"]) is False]
    if untested:
        print(f"  Not tested yet with their current rule ({len(untested)}): {', '.join(untested[:10])}"
              + ("..." if len(untested) > 10 else ""))
        if not yes("  Pack it anyway?"):
            return
    out = setfile.pack(path, [p for p, _ in reports], path.parent / "to send" / f"{path.stem}.zip")
    print(f"\nReady: {out}")
    print(f"  The set, and {len(reports)} test report(s). Send it to the Prism Achievers team, with a video of the hardest unlocks.")


def open_folder(folder: Path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
    print(f"  {folder}")


def set_menu(path: Path) -> None:
    while True:
        try:
            data = setfile.load(path)
        except (OSError, ValueError) as e:
            print(f"\n{path.name} can't be read: {e}\nFix it in a text editor, then come back.")
            return
        if (why := setfile.unusable(data)):
            print(f"\n{path.name} can't be opened: {why}.\nFix it in a text editor, then come back.")
            return
        achs, vals = data["achievements"], data["fields"]
        ruled = sum(1 for a in achs if a.get("condition"))
        found = sum(1 for f in vals.values() if f.get("src") != "memory" or tracker._has_route(f))
        done = _tested(path, data)
        try:
            i = choose(f"=== {data['name']} ===",
                       [f"Achievements   {len(achs)}, {ruled} with a rule", f"Values         {len(vals)}, {found} found",
                        f"Test it live   {sum(done.values())} of {len(done)} tested", "Check for mistakes", "Pack it to send",
                        "Open the folder"], "Back to your sets")
        except Back:
            return
        with contextlib.suppress(Back):
            (achievements_menu, values_menu, test_live, show_check, pack, lambda p: open_folder(p.parent))[i](path)


def main_menu(folder: Path) -> None:
    print("Prism Achievers set maker")
    print(f"Your sets are in {folder}")
    print("In every question, Enter alone goes back.")
    while True:
        files = sorted(folder.glob("*.json"))
        names = []
        for f in files:
            try:
                names.append(str(setfile.load(f).get("name") or f.stem))
            except (OSError, ValueError):
                names.append(f"{f.name} (can't be read)")
        try:
            i = choose("Your sets", names + ["+ Start a new set", "+ Bring in a set file you already have"], "Quit")
        except Back:
            return
        try:
            path = files[i] if i < len(files) else new_set(folder) if i == len(files) else bring_in(folder)
        except Back:
            continue
        set_menu(path)


def main() -> int:
    tracker._safe_console()
    ap = argparse.ArgumentParser(prog="python -m prism make-set", description="Make an achievement set for a game you own.")
    ap.add_argument("--check", metavar="FILE", type=Path, help="only check this set file (exit code 1 if it has problems)")
    args = ap.parse_args()
    if args.check:
        return 0 if show_check(args.check) else 1
    try:
        with workshop(my_folder()) as folder:
            main_menu(folder)
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
