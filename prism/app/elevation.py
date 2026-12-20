# SPDX-License-Identifier: GPL-3.0-or-later
"""Administrator rights: the app never asks for them.

An earlier test build could register a scheduled task that started the app as administrator (to read
games that run as administrator). The app lives in a folder the user can write to, so any program on the
PC could have swapped it and been started as administrator through that task: it's gone. What's left:
  - task_exists() / unregister_task(): the installer and uninstaller remove a task an earlier build left.
  - open_target(): links and files open in the user's normal apps, even from an elevated copy.
A game that runs as administrator can't be read; the app says so (tracker.NOTIFY) and how to fix it.
"""
from __future__ import annotations

import os
import subprocess
import sys

TASK = "Prism Achievers"
NO_WINDOW = 0x08000000                 # CREATE_NO_WINDOW: no console flash for schtasks


def is_elevated() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (OSError, AttributeError):
        return False


def _schtasks(*args: str) -> int:
    try:
        return subprocess.run(["schtasks.exe", *args], capture_output=True, creationflags=NO_WINDOW,
                              timeout=20).returncode
    except (OSError, subprocess.SubprocessError):
        return 1


def task_exists() -> bool:
    return sys.platform == "win32" and _schtasks("/Query", "/TN", TASK) == 0


def unregister_task() -> int:
    """Run elevated by the uninstaller."""
    return _schtasks("/Delete", "/TN", TASK, "/F")


def open_target(target: str) -> None:
    """Open a web address or a file in the user's normal (not elevated) apps."""
    if sys.platform == "win32" and is_elevated():
        # Explorer hands the request to the desktop's own Explorer, which runs without admin rights.
        subprocess.Popen(["explorer.exe", target])
        return
    if sys.platform == "win32" and not target.startswith(("http:", "https:", "file:")):
        os.startfile(target)  # noqa: S606
        return
    if sys.platform != "win32" and not target.startswith(("http:", "https:", "file:")):
        subprocess.Popen(["xdg-open", target])
        return
    import webbrowser
    webbrowser.open(target)
