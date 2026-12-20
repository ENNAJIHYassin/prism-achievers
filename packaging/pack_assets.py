#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare the app's copy of the game sets and sounds (run by packaging/build_app.bat before PyInstaller).

The project keeps full-size 256 px PNG badges (for the website). The app never shows a badge larger
than 72 px, so its copy gets 128 px WebP badges instead: about a tenth of the size. Set files are
copied with their "icon" paths pointed at the WebP files; developer-only sets stay out.
Sounds: only the files the app plays (leftovers such as the old bronze sounds stay out), as IMA ADPCM WAVs (adpcm.py).

The packed folder also gets index.json, the list of every set and the SHA-256 of each of its files.
The same packing makes the copy the website serves to the app (server/seed_sets.py: public/app-sets/),
and the app compares the two lists to download only what changed (catalog.py).

    python packaging/pack_assets.py  ->  build_assets/sets/ and build_assets/sounds/

The art (badge pictures and sounds) isn't in this repository. The official build runs inside the website's
repository, which has this one as app/ and keeps the art beside it: <art>/games/icons/ and <art>/sounds/.
PRISM_ART points elsewhere. Without art, the sets are packed with no badges and no sounds: the app then gets
the badges from the website when it starts, and plays its built-in chime.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent       # the repository
sys.path.insert(0, str(ROOT))
from prism.ui import adpcm  # noqa: E402

SRC = ROOT / "sets"


def art_root() -> Path | None:
    """Where the badge pictures and sounds are: PRISM_ART, or the website repository around this one."""
    for d in (os.environ.get("PRISM_ART"), ROOT.parent):
        if d and (Path(d) / "games" / "icons").is_dir():
            return Path(d)
    return None


ART = art_root()
OUT = ROOT / "build_assets" / "sets"
SIZE = 128
SOUNDS_OUT = ROOT / "build_assets" / "sounds"
# The sound family the app plays (sounds.sound_path): each tier, its rare variant, and Master's two parts.
SOUND_FILES = ["silver", "silver_rare", "gold", "gold_rare", "diamond", "diamond_rare",
               "master_open", "master_open_rare", "master_close"]


def pack_sounds(src: Path | None = (ART / "sounds") if ART else None, out: Path = SOUNDS_OUT) -> int:
    """The unlock sounds, compressed. No art: an empty folder, and the app plays its built-in chime."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    total = 0
    if src is None:
        return 0
    for name in SOUND_FILES:
        f = src / f"{name}.wav"
        if not f.is_file():
            raise FileNotFoundError(f"missing sound: {f}")
        total += adpcm.encode(f, out / f.name)   # IMA ADPCM: 4x smaller, Windows plays it the same way
    return total


FORMAT = 1


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _webp(src_icon: Path, dst: Path, size: int) -> tuple[int, int]:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_icon) as im:
        im.convert("RGBA").resize((size, size), Image.LANCZOS).save(dst, "WEBP", quality=90, method=4)   # 6 is 50x slower for 5% smaller
    return src_icon.stat().st_size, dst.stat().st_size


def pack(src: Path = SRC, out: Path = OUT, size: int = SIZE, generated: str | None = None,
         art: Path | None = (ART / "games") if ART else None) -> dict:
    """`src`: the sets (*.json). `art`: the folder holding their icons/ (no art: sets without badges)."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    before = after = 0
    games = 0
    index = {"format": FORMAT, "generated": generated or datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "sets": {}}
    for p in sorted(src.glob("*.json")):
        if p.name.endswith((".counters.json", ".unlocks.json")):
            continue
        game = json.loads(p.read_text(encoding="utf-8"))
        if game.get("dev"):
            continue                                   # the demo game is for development only
        games += 1
        for a in game.get("achievements", []):
            icon = a.get("icon")
            if not icon:
                continue
            src_icon = (art or src) / icon
            if not src_icon.is_file():
                a.pop("icon")
                continue
            webp = Path(icon).with_suffix(".webp")
            b, a_ = _webp(src_icon, out / webp, size)
            before += b
            after += a_
            a["icon"] = webp.as_posix()
        # The Master the app adds to sets that don't list one (tracker.ensure_master) has its badge here.
        master = (art or src) / "icons" / game["id"] / "master.png"
        if master.is_file() and not (out / "icons" / game["id"] / "master.webp").exists():
            b, a_ = _webp(master, out / "icons" / game["id"] / "master.webp", size)
            before += b
            after += a_
        (out / p.name).write_text(json.dumps(game, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        files = {p.name: sha256(out / p.name)}
        icons = out / "icons" / game["id"]
        if icons.is_dir():
            files.update({f"icons/{game['id']}/{f.name}": sha256(f) for f in sorted(icons.iterdir()) if f.is_file()})
        entry = {"name": game.get("name", game["id"]), "sha": files[p.name], "files": files}
        if game.get("min_app"):
            entry["min_app"] = game["min_app"]       # needs a newer app (a new kind of reader): older apps skip it
        index["sets"][game["id"]] = entry
    (out / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    return {"games": games, "icons_before": before, "icons_after": after}


if __name__ == "__main__":
    if not ART:
        print("No art found (the website repository around this one, or PRISM_ART): packing the sets without "
              "badges and sounds. Fine for a test build; an official release needs the art.")
    r = pack()
    print(f"Packed {r['games']} game set(s): badges {r['icons_before'] / 1e6:.1f} MB -> "
          f"{r['icons_after'] / 1e6:.2f} MB")
    size = pack_sounds()
    print(f"Packed {len(SOUND_FILES)} sounds: {size / 1e6:.1f} MB" if size else "No sounds packed (no art).")
    sys.exit(0)
