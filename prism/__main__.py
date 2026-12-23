# SPDX-License-Identifier: GPL-3.0-or-later
"""Prism Achievers from the command line (the packaged app runs this too: PrismAchievers.exe).

    python -m prism                       the tray app (--no-tray --seconds N for a test run, --version)
    python -m prism tracker <command>     the tracker: launch, watch, status, list, paths, inspect, reset,
                                          hunt, locate, sync... (python -m prism tracker --help)
    python -m prism make-set              the set maker: a guided way to make an achievement set
    python -m prism popup --demo 8        sample popups of every tier and rarity
    python -m prism steam-panel run|off   the achievements panel inside Steam
    python -m prism steam-toast probe     developer tools for Steam's own popups and Big Picture
    python -m prism steam-bpm section

The app starts itself again for its popup window (--popup) and its "Link this PC" window (--link-window).
"""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):        # started as a file (prism/__main__.py): make `import prism` work
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

COMMANDS = {
    "tracker": "prism.core.tracker",
    "make-set": "prism.authoring.make_set",
    "popup": "prism.ui.popup",
    "steam-panel": "prism.steam.panel",
    "steam-toast": "prism.steam.toast",
    "steam-bpm": "prism.steam.bpm",
}


def main() -> int:
    argv = sys.argv[1:]
    if "--popup" in argv:                                   # the popup window (its own process)
        from prism.ui import popup
        sys.argv = [sys.argv[0]]
        popup.main()
        return 0
    if "--link-window" in argv:                             # the "Link this PC" window: CODE URL SECONDS
        from prism.app import linkwin
        return linkwin.main(argv[argv.index("--link-window") + 1:])
    if argv and argv[0] in COMMANDS:
        import importlib
        module = importlib.import_module(COMMANDS[argv[0]])
        sys.argv = [f"prism {argv[0]}", *argv[1:]]
        return module.main() or 0
    from prism.app import tray
    return tray.main(argv) or 0


if __name__ == "__main__":
    sys.exit(main())
