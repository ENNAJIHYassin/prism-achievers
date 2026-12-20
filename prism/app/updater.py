# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps the app itself up to date, quietly.

Every few hours the app asks the website for the newest version (/api/v1/app/latest, which
tools/release.py publishes). A newer installer is downloaded in the background into <data>/updates and
checked against its SHA-256 and size. Once it's there and no game is being tracked, it runs silently:
the installer closes the app (installer.iss: CloseRunningApp), replaces it, keeps the player's choices
(start with Windows and so on) and starts it again (/RESTARTAPP=1). The player sees one notification
afterwards: "Updated to 0.2.0". Their unlocks live in the data folder, so nothing is lost.

If the running app is code-signed, the installer must be signed by the same publisher. And when the app
has a release key built in (release_key.py), the release must carry a valid signature from that key
(release_sig.py), so a release put on the website by anyone else is never installed. A version that
fails to install twice is skipped until a newer one comes out.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from prism.app import release_key
from prism.app import release_sig

LATEST_PATH = "/api/v1/app/latest"
TIMEOUT = 30
MAX_INSTALLER_BYTES = 300_000_000
MAX_ATTEMPTS = 2
_FILE = re.compile(r"^PrismAchieversSetup-[0-9][0-9.]*\.exe$")


def version_tuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:3])


def newer(candidate: str, current: str) -> bool:
    return version_tuple(candidate) > version_tuple(current)


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def signed_by_us(info: dict, key: str | None = None) -> bool:
    """The release carries a valid signature from the key built into this app (or this app has none yet)."""
    key = release_key.PUBLIC_KEY if key is None else key
    if not key:
        return True
    try:
        sig = bytes.fromhex(str(info.get("sig") or ""))
        msg = release_sig.message(str(info["version"]), str(info["file"]), str(info["sha256"]), int(info["size"]))
        return release_sig.verify(bytes.fromhex(key), msg, sig)
    except (KeyError, TypeError, ValueError):
        return False


def can_self_update() -> bool:
    """Only the installed Windows app updates itself (running from source: git pull)."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def signer(path: Path) -> str | None:
    """The publisher a file is validly signed by (Windows Authenticode), or None."""
    if sys.platform != "win32":
        return None
    p = str(path).replace("'", "''")
    cmd = ("$s = Get-AuthenticodeSignature -LiteralPath '" + p + "'; "
           "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                             text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


class Updater:
    """check(): ask the website, download a newer installer. ready(): one is waiting. install(): run it."""

    def __init__(self, server: str, version: str, data_dir: Path):
        self.server = server.rstrip("/")
        self.version = version
        self.dir = Path(data_dir) / "updates"
        self.pending_path = self.dir / "pending.json"

    # ------------------------------------------------------------------ the waiting installer
    def pending(self) -> dict | None:
        p = _read_json(self.pending_path, None)
        if not isinstance(p, dict) or not newer(p.get("version", ""), self.version):
            return None
        if p.get("attempts", 0) >= MAX_ATTEMPTS or not (self.dir / p.get("file", "?")).is_file():
            return None
        return p

    def ready(self) -> bool:
        return self.pending() is not None

    def clean(self) -> None:
        """Removes installers for versions not newer than this one (after an update, or a stale download)."""
        keep = (_read_json(self.pending_path, {}) or {}).get("file") if self.pending() else None
        if not self.dir.is_dir():
            return
        for f in self.dir.iterdir():
            if f.suffix in (".exe", ".part") and f.name != keep:
                try:
                    f.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------------ finding and downloading
    def latest(self) -> dict | None:
        req = urllib.request.Request(self.server + LATEST_PATH, headers={"User-Agent": f"prism-achievers/{self.version}"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                info = json.loads(r.read(100_000).decode())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None                      # nothing published yet
            raise
        if not isinstance(info, dict) or not _FILE.match(str(info.get("file", ""))):
            return None
        if not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", ""))):
            return None
        if not (0 < int(info.get("size") or 0) <= MAX_INSTALLER_BYTES):
            return None
        if not signed_by_us(info):
            return None                          # not signed with our release key: never installed
        return info

    def check(self) -> dict | None:
        """Downloads the newest installer if it's newer than this app. Returns its info when one is ready."""
        info = self.latest()
        if not info or not newer(info["version"], self.version):
            self.clean()
            return None
        old = _read_json(self.pending_path, {}) or {}
        if old.get("version") == info["version"] and old.get("sha256") == info["sha256"]:
            if old.get("attempts", 0) >= MAX_ATTEMPTS:
                return None                      # this one failed twice: wait for the next version
            if (self.dir / info["file"]).is_file():
                return self.pending()
        url = info.get("url") or f"{self.server}/download/{info['file']}"
        if url.startswith("/"):
            url = self.server + url
        self._download(url, info)
        _write_json(self.pending_path, {"version": info["version"], "file": info["file"], "sha256": info["sha256"],
                                        "size": info["size"], "attempts": 0, "notes": info.get("notes", ""),
                                        "sig": info.get("sig")})
        self.clean()
        return self.pending()

    def _download(self, url: str, info: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        part = self.dir / (info["file"] + ".part")
        h, n = hashlib.sha256(), 0
        req = urllib.request.Request(url, headers={"User-Agent": f"prism-achievers/{self.version}"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                n += len(chunk)
                if n > int(info["size"]):
                    break
                h.update(chunk)
                f.write(chunk)
        if n != int(info["size"]) or h.hexdigest() != info["sha256"]:
            part.unlink(missing_ok=True)
            raise ValueError("the downloaded installer doesn't match its checksum")
        os.replace(part, self.dir / info["file"])

    # ------------------------------------------------------------------ installing
    def verify(self, p: dict) -> bool:
        path = self.dir / p["file"]
        try:
            data = path.read_bytes()
        except OSError:
            return False
        if len(data) != int(p["size"]) or hashlib.sha256(data).hexdigest() != p["sha256"]:
            return False
        if not signed_by_us(p):
            return False
        own = signer(Path(sys.executable)) if can_self_update() else None
        return own is None or signer(path) == own       # signed app: only an installer from the same publisher

    def install(self) -> bool:
        """Starts the waiting installer, silently, detached from the app (it closes the app, then restarts
        it). Returns True if it started; the caller should then stop doing anything important."""
        p = self.pending()
        if not p or not can_self_update():
            return False
        p["attempts"] = p.get("attempts", 0) + 1
        _write_json(self.pending_path, p)
        if not self.verify(p):
            print("  (update: the downloaded installer failed its checks; it will be downloaded again)", flush=True)
            (self.dir / p["file"]).unlink(missing_ok=True)
            return False
        flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | NO_WINDOW
        try:
            subprocess.Popen([str(self.dir / p["file"]), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                              "/RESTARTAPP=1", f"/LOG={self.dir / 'install.log'}"],
                             creationflags=flags, close_fds=True, cwd=str(self.dir))
        except OSError as e:
            print(f"  (update: couldn't start the installer: {e})", flush=True)
            return False
        print(f"  (update: installing {p['version']})", flush=True)
        return True
