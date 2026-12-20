# SPDX-License-Identifier: GPL-3.0-or-later
"""The tests import the app (prism), the packaging scripts and the tools as modules, and testart from here."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "packaging", ROOT / "tools", Path(__file__).resolve().parent):
    sys.path.insert(0, str(p))
