# SPDX-License-Identifier: GPL-3.0-or-later
"""TrackMania Nations Forever: the player's campaign progress, from the replays the game writes.

The game saves a replay of your best run on a track the moment you cross the finish line
(Documents/TrackMania/Tracks/Replays/Autosaves/<login>_<track>.Replay.Gbx), and a player can save any
other run from the results screen ("Save replay"). Every replay in Tracks/Replays counts, if:
  * the game marks it valid ("validable"),
  * it was driven by a profile on this PC (Documents/TrackMania/Profiles/<login>.Profile.Gbx, a real
    profile file with that login inside it), so someone else's downloaded or copied replay never counts,
  * its input list lasts exactly as long as its time (a header edited by hand won't match), and
  * it's on one of the 65 campaign tracks (trackmania_campaign.json: uids and medal times read from
    the game's own track files).

flat(user_dir) returns the counts the TrackMania set's rules read. Read-only; replays are parsed once
and cached by size and modification time.

flat(user_dir, since=t) counts only replays written at or after t (the moment tracking began, as the game
started): a run driven while the app watched, and only if it fits in the time the game had been running. A best time never goes back to "not met", so this, not growth, is what
lets an imported (Casual) unlock be earned again as Verified (tracker.LiveState).
"""
from __future__ import annotations

import json
from pathlib import Path

from prism.readers import tm_gbx

CAMPAIGN = json.loads((Path(__file__).resolve().parent / "trackmania_campaign.json").read_text(encoding="utf-8"))["tracks"]
BY_UID = {t["uid"]: t for t in CAMPAIGN}
GROUPS = ["white", "green", "blue", "red", "black"]
SO_CLOSE_MS = 100
_cache: dict[str, tuple[int, int, dict | None]] = {}


def profiles(user_dir: Path) -> set[str]:
    """The logins of the profiles on this PC: only real profile files the game wrote (a GBX file with the
    login inside it), so an empty file named after someone else's login doesn't make their replays count."""
    out = set()
    try:
        files = [p for p in (user_dir / "Profiles").iterdir() if p.name.lower().endswith(".profile.gbx")]
    except OSError:
        return out
    for p in files:
        login = p.name[:-len(".Profile.Gbx")]
        try:
            with p.open("rb") as f:
                data = f.read(4 << 20)
        except OSError:
            continue
        if data[:3] == b"GBX" and login and login.encode("utf-8") in data:
            out.add(login)
    return out


def replay_files(user_dir: Path) -> list[Path]:
    root = user_dir / "Tracks" / "Replays"
    try:
        return sorted(p for p in root.rglob("*") if p.name.lower().endswith(".replay.gbx") and p.is_file())
    except OSError:
        return []


def signature(user_dir: Path | None) -> tuple:
    """Changes whenever a replay or profile is added, removed or rewritten."""
    if user_dir is None:
        return (None,)
    sig = []
    try:
        profile_files = sorted((user_dir / "Profiles").glob("*"))
    except OSError:
        profile_files = []
    for p in replay_files(user_dir) + profile_files:
        try:
            st = p.stat()
            sig.append((p.name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return tuple(sig)


def _read(p: Path) -> dict | None:
    try:
        st = p.stat()
    except OSError:
        return None
    key = str(p)
    hit = _cache.get(key)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    try:
        r = tm_gbx.read_replay(p)
    except Exception:   # noqa: BLE001 - a replay mid-write or damaged: skipped, re-read when it changes
        r = None
    _cache[key] = (st.st_mtime_ns, st.st_size, r)
    return r


def counted(r: dict | None, logins: set[str]) -> bool:
    return bool(r and r["valid"] and r["login"] in logins and r["consistent"] and r["inputs"]
                and r["uid"] in BY_UID and r["best"] > 0)


def written_since(p: Path, since: float | None) -> bool:
    if since is None:
        return True
    try:
        return p.stat().st_mtime >= since
    except OSError:
        return False


DRIVE_SLACK_S = 5.0


def driven_since(p: Path, r: dict, since: float) -> bool:
    """A run seen live has to fit between the moment the game started (since) and the moment its replay
    was written: a 50-second run can't appear 10 seconds after starting the game (copied in, not driven)."""
    try:
        written = p.stat().st_mtime
    except OSError:
        return False
    return r.get("best", 0) / 1000.0 <= written - since + DRIVE_SLACK_S


def flat(user_dir: Path, since: float | None = None) -> dict:
    logins = profiles(user_dir)
    runs: dict[str, list[dict]] = {}
    rejected = 0
    for p in replay_files(user_dir):
        if not written_since(p, since):
            continue
        r = _read(p)
        if since is not None and r and not driven_since(p, r, since):
            rejected += 1                           # a run longer than the game had been running
            continue
        if counted(r, logins):
            runs.setdefault(BY_UID[r["uid"]]["code"], []).append(r)
        else:
            rejected += 1
    best = {code: min(x["best"] for x in rs) for code, rs in runs.items()}
    track = {t["code"]: t for t in CAMPAIGN}

    def medal(code: str, m: str) -> bool:
        return code in best and best[code] <= track[code][m]

    def count(pred, codes=None) -> int:
        return sum(1 for t in CAMPAIGN if (codes is None or t["code"] in codes) and pred(t["code"]))

    def codes(group: str | None = None, kind: str | None = None) -> set[str]:
        return {t["code"] for t in CAMPAIGN if (group is None or t["group"] == group) and (kind is None or t["kind"] == kind)}

    def any_run(code: str, pred) -> bool:
        return any(pred(r) for r in runs.get(code, []))

    clean = {c for c in runs if any_run(c, lambda r: r["respawns"] == 0)}
    out = {"finished_all": len(best), "replays_counted": sum(len(v) for v in runs.values()),
           "replays_rejected": rejected}
    for g in GROUPS:
        out[f"finished_{g}"] = count(lambda c: c in best, codes(g))
        out[f"gold_{g}"] = count(lambda c: medal(c, "gold"), codes(g))
        out[f"author_{g}"] = count(lambda c: medal(c, "author"), codes(g))
    out.update({
        "bronze_all": count(lambda c: medal(c, "bronze")),
        "silver_all": count(lambda c: medal(c, "silver")),
        "gold_all": count(lambda c: medal(c, "gold")),
        "author_all": count(lambda c: medal(c, "author")),
        "gold_acrobatic": count(lambda c: medal(c, "gold"), codes(kind="acrobatic")),
        "gold_obstacle": count(lambda c: medal(c, "gold"), codes(kind="obstacle")),
        "author_speed": count(lambda c: medal(c, "author"), codes(kind="speed")),
        "clean_all": len(clean),
        "clean_endurance": len(clean & codes(kind="endurance")),
        # Gold and clean in the same run, on a White track.
        "purist_white": sum(1 for c in codes("white") if any_run(c, lambda r, c=c: r["respawns"] == 0
                                                                 and r["best"] <= track[c]["gold"])),
        "so_close": sum(1 for c, b in best.items() if 0 < b - track[c]["author"] <= SO_CLOSE_MS),
        "a01_finished": int("A01" in best),
        "a04_best": best.get("A04"),
        "d15_clean": int("D15" in clean),
        "e05_finished": int("E05" in best),
        "e05_best": best.get("E05"),
        "e05_clean": int("E05" in clean),
        "longest_air": max((r["longest_air"] for rs in runs.values() for r in rs), default=0.0),
        "air_total": max((r["air_total"] for rs in runs.values() for r in rs), default=0.0),
        "top_kmh": max((r["top_kmh"] for rs in runs.values() for r in rs), default=0.0),
        "d12_full_gas": int(any_run("D12", lambda r: r["gas_full"])),
        "d14_nobrake_gold": int(any_run("D14", lambda r: not r["braked"] and r["best"] <= track["D14"]["gold"])),
        "a12_noleft_gold": int(any_run("A12", lambda r: not r["steered_left"] and r["best"] <= track["A12"]["gold"])),
    })
    return out
