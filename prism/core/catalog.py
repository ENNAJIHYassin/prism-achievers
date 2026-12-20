# SPDX-License-Identifier: GPL-3.0-or-later
"""The achievement sets the app knows, kept up to date from the website.

The installer brings a copy of every set (pack_assets.py: build_assets/games, with index.json). The app
doesn't track from that copy directly: it keeps its working copy in the data folder (<data>/sets) and
points tracker.GAMES_DIR there, so a set can change without reinstalling the app:

  - on start, sets the installer brought that are newer than the working copy are copied in;
  - then, every few hours, the website's list (/app-sets/index.json, made by server/seed_sets.py)
    is compared with the working copy, and only the files that changed are downloaded.

Both lists carry a "generated" time and the SHA-256 of every file. A set is replaced only by a newer
list with different content, every file is checked against its SHA-256 before it's used, and the set
file goes in last, so a half-finished download never leaves a set pointing at missing badges.
A set the website no longer lists is taken out of the app (unlocks are never touched; they live in
separate files). Sets that need a newer app ("min_app") wait for the app to update.

Running from source (python -m prism) keeps using the repository's sets/ folder, unless PRISM_SETS=download.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

from prism import paths
from prism.core import tracker

INDEX = "index.json"
REMOTE_PATH = "/app-sets"          # on the website: /app-sets/index.json and the files it lists
MAX_INDEX_BYTES = 2_000_000
MAX_FILE_BYTES = 4_000_000
TIMEOUT = 20
_SAFE = re.compile(r"^(?:[a-z0-9_]+\.json|icons/[a-z0-9_]+/[A-Za-z0-9_.-]+\.(?:webp|png))$")


def bundled_dir() -> Path:
    """The installer's copy (in the packaged app, next to the code: PyInstaller's folder)."""
    return paths.SETS_DIR


def local_dir() -> Path:
    return tracker.data_dir() / "sets"


def enabled() -> bool:
    return bool(getattr(sys, "frozen", False)) or os.environ.get("PRISM_SETS") == "download"


def _version(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0")[:3])


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_bytes(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, p)


class Catalog:
    """The working copy: <dir>/<set>.json, <dir>/icons/<set>/..., and <dir>/.catalog (JSON; not *.json, so
    nothing mistakes it for a set), which records for
    each set where it came from ("bundle" or "server"), its list's "generated" time and its files."""

    def __init__(self, directory: Path, app_version: str):
        self.dir = Path(directory)
        self.app_version = app_version
        self.state_path = self.dir / ".catalog"
        self.state = _read_json(self.state_path, {})
        self.state.setdefault("sets", {})

    def _save_state(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        _write_bytes(self.state_path, json.dumps(self.state, indent=1).encode())

    # ------------------------------------------------------------------ checks
    def _usable(self, gid: str, entry: dict) -> bool:
        if not re.fullmatch(r"[a-z0-9_]+", gid or "") or not isinstance(entry, dict):
            return False
        files = entry.get("files")
        if not isinstance(files, dict) or f"{gid}.json" not in files or entry.get("sha") != files.get(f"{gid}.json"):
            return False
        for rel, sha in files.items():
            if not _SAFE.match(rel) or not re.fullmatch(r"[0-9a-f]{64}", str(sha)):
                return False
            if rel.endswith(".json") and rel != f"{gid}.json":
                return False
            if rel.startswith("icons/") and not rel.startswith(f"icons/{gid}/"):
                return False
        return _version(entry.get("min_app", "0")) <= _version(self.app_version)

    def _have(self, rel: str, sha: str) -> bool:
        try:
            return _sha((self.dir / rel).read_bytes()) == sha
        except OSError:
            return False

    def is_current(self, gid: str, entry: dict) -> bool:
        st = self.state["sets"].get(gid)
        return bool(st) and st.get("sha") == entry["sha"] and self._have(f"{gid}.json", entry["sha"])

    # ------------------------------------------------------------------ changes
    def install(self, gid: str, entry: dict, fetch, source: str, generated: str) -> None:
        """Puts one set in place. fetch(rel) returns a file's bytes; files already here are kept."""
        incoming = {}
        for rel, sha in entry["files"].items():
            if self._have(rel, sha):
                continue
            data = fetch(rel)
            if len(data) > MAX_FILE_BYTES or _sha(data) != sha:
                raise ValueError(f"{rel}: the download doesn't match its checksum")
            incoming[rel] = data
        main = f"{gid}.json"
        for rel, data in sorted(incoming.items(), key=lambda kv: kv[0] == main):   # the set file last
            _write_bytes(self.dir / rel, data)
        old = (self.state["sets"].get(gid) or {}).get("files", {})
        for rel in set(old) - set(entry["files"]):
            if _SAFE.match(rel):
                try:
                    (self.dir / rel).unlink()
                except OSError:
                    pass
        self.state["sets"][gid] = {"sha": entry["sha"], "from": source, "generated": generated,
                                   "files": entry["files"], "name": entry.get("name", gid)}
        self._save_state()

    def remove(self, gid: str) -> None:
        st = self.state["sets"].pop(gid, None) or {}
        for rel in st.get("files", {}):
            if _SAFE.match(rel):
                try:
                    (self.dir / rel).unlink()
                except OSError:
                    pass
        shutil.rmtree(self.dir / "icons" / gid, ignore_errors=True)
        self._save_state()

    def apply(self, index: dict, fetch, source: str) -> dict:
        """Brings the working copy up to `index` (a list: the installer's or the website's).
        Returns {"added": [names], "updated": [names], "removed": [names], "failed": [ids]}."""
        out = {"added": [], "updated": [], "removed": [], "failed": []}
        if not isinstance(index, dict) or index.get("format") != 1 or not isinstance(index.get("sets"), dict):
            return out
        generated = str(index.get("generated") or "")
        for gid, entry in index["sets"].items():
            if not self._usable(gid, entry):
                continue
            st = self.state["sets"].get(gid)
            if self.is_current(gid, entry):
                continue
            if st and self._have(f"{gid}.json", st.get("sha", "")) and str(st.get("generated") or "") > generated:
                continue                      # what's here is newer than this list
            try:
                self.install(gid, entry, fetch, source, generated)
            except (OSError, ValueError) as e:
                print(f"  (sets: couldn't update {gid}: {e})", flush=True)
                out["failed"].append(gid)
                continue
            out["updated" if st else "added"].append(entry.get("name", gid))
        if source == "server" and index["sets"]:
            for gid in list(self.state["sets"]):
                st = self.state["sets"][gid]
                if gid not in index["sets"] and str(st.get("generated") or "") < generated:
                    self.remove(gid)            # taken off the website
                    out["removed"].append(st.get("name", gid))
        return out

    # ------------------------------------------------------------------ the two sources
    def from_bundle(self, bundle: Path) -> dict:
        index = _read_json(bundle / INDEX, None)
        return self.apply(index, lambda rel: (bundle / rel).read_bytes(), "bundle") if index else {}

    def from_server(self, server: str) -> dict:
        base = server.rstrip("/") + REMOTE_PATH
        index = json.loads(_get(f"{base}/{INDEX}", MAX_INDEX_BYTES))
        return self.apply(index, lambda rel: _get(f"{base}/{rel}", MAX_FILE_BYTES), "server")


def _get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "prism-achievers", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{url}: too large")
    return data


# ---------------------------------------------------------------------- the app's entry points

def activate(app_version: str) -> Catalog | None:
    """At start: fill the working copy from the installer's sets and track from it. None when running
    from source (the repository's sets/ folder is used as it is)."""
    if not enabled():
        return None
    cat = Catalog(local_dir(), app_version)
    try:
        cat.from_bundle(bundled_dir())
    except OSError as e:
        print(f"  (sets: {e})", flush=True)
    if any(cat.dir.glob("*.json")):
        tracker.GAMES_DIR = cat.dir
    return cat


def check(cat: Catalog | None, server: str) -> dict:
    """Downloads what changed on the website. Quiet when offline: it simply tries again later."""
    if cat is None:
        return {}
    try:
        out = cat.from_server(server)
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"  (sets: no update check: {getattr(e, 'reason', e)})", flush=True)
        return {}
    if any(out.get(k) for k in ("added", "updated", "removed")):
        tracker.GAMES_DIR = cat.dir
        print(f"  (sets: added {out['added']}, updated {out['updated']}, removed {out['removed']})", flush=True)
    return out
