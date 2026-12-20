# SPDX-License-Identifier: GPL-3.0-or-later
"""Where things are: in this repository when running from source, or in the packaged app (PyInstaller unpacks
it into sys._MEIPASS, with the folders packaging/build_app.bat adds: sets/, sounds/ and app.ico)."""
from __future__ import annotations

import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
PACKAGE = Path(__file__).resolve().parent                     # prism/
ROOT = Path(getattr(sys, "_MEIPASS", PACKAGE.parent)) if FROZEN else PACKAGE.parent
SETS_DIR = ROOT / "sets"            # the achievement sets (from source: the repository's own; packaged: the installer's)
SOUND_DIR = ROOT / "sounds"         # the unlock sounds (not in the repository: sounds.py makes a chime without them)
APP_ICON = ROOT / "app.ico"         # the packaged app's icon (from source the tray draws the mark itself)
WORK = PACKAGE.parent / "test-output"   # logs and notes of the developer tools (hunts, traces, Steam dumps)


def self_command(*args: str) -> list[str]:
    """How to start this app again with `args` (the popup, the link window): the .exe, or Python on prism/."""
    if FROZEN:
        return [sys.executable, *args]
    return [sys.executable, str(PACKAGE / "__main__.py"), *args]
