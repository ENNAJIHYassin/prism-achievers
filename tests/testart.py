# SPDX-License-Identifier: GPL-3.0-or-later
"""Stand-in art for the tests: the real badges and sounds aren't in this repository (pack_assets.py).

fake_art() makes a folder like the website repository's: games/icons/<set>/<badge>.png for every badge the sets
name (plus each set's master.png), and sounds/<tier>.wav for every sound the app plays, made by sounds.py.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
_MADE: list[Path] = []


def fake_art() -> Path:
    """The folder (made once per test run): <it>/games/icons/... and <it>/sounds/*.wav."""
    if _MADE:
        return _MADE[0]
    import pack_assets
    from prism.ui import sounds
    root = Path(tempfile.mkdtemp()) / "art"
    for p in sorted((ROOT / "sets").glob("*.json")):
        game = json.loads(p.read_text(encoding="utf-8"))
        icons = {a["icon"] for a in game.get("achievements", []) if a.get("icon")}
        icons.add(f"icons/{game['id']}/master.png")
        for i, icon in enumerate(sorted(icons)):
            f = root / "games" / icon
            f.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (256, 256), (40 + i % 200, 90, 160, 255)).save(f)
    (root / "sounds").mkdir(parents=True)
    for name in pack_assets.SOUND_FILES:
        sounds.write_wav(root / "sounds" / f"{name}.wav", sounds.compose("master" if name.startswith("master") else name.removesuffix("_rare")))
    _MADE.append(root)
    return root


def games_with_icons() -> Path:
    """A copy of games/ with the stand-in badges in it, for code that reads both from one folder."""
    out = Path(tempfile.mkdtemp()) / "games"
    shutil.copytree(ROOT / "sets", out)
    shutil.copytree(fake_art() / "games" / "icons", out / "icons")
    return out
