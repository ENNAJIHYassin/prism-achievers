#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes build/version_info.txt for PyInstaller (--version-file): the name, version and description
Windows shows for PrismAchievers.exe (in its Properties, Task Manager, and notifications), instead of
just the file name. The version comes from APP_VERSION in prism/app/tray.py.

    python tools/make_version_file.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    v = re.search(r'^APP_VERSION = "([^"]+)"', (ROOT / "prism" / "app" / "tray.py").read_text(encoding="utf-8"), re.M).group(1)
    nums = (tuple(int(x) for x in re.findall(r"\d+", v)) + (0, 0, 0, 0))[:4]
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Prism Achievers'),
      StringStruct('FileDescription', 'Prism Achievers'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'PrismAchievers'),
      StringStruct('LegalCopyright', '\\u00a9 Prism Achievers'),
      StringStruct('OriginalFilename', 'PrismAchievers.exe'),
      StringStruct('ProductName', 'Prism Achievers'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    out = ROOT / "build" / "version_info.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"{out.relative_to(ROOT)}: Prism Achievers {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
