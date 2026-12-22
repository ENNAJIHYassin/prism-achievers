#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Publish a built installer: every installed app updates itself to it within a few hours.

Run after packaging\build_app.bat (from the repository's top folder):
    python packaging/release.py                      the installer for APP_VERSION (prism/app/tray.py)
    python packaging/release.py --notes "Fixes XIII's document count"     (or several: --notes "..." --notes "...")
    python packaging/release.py --local              into the local test server's storage instead (npm run dev)
    python packaging/release.py --local --file dist\PrismAchieversSetup-0.2.1.exe     a given installer

Uploads dist/PrismAchieversSetup-<version>.exe to the Cloudflare R2 bucket the website reads, then
changelog.json (every version's notes, for the Download page), then latest.json ({version, file, sha256,
size, notes, published}) last, so the app never sees a release whose installer isn't there yet. The
website's Download button then points at it too.

The notes live in changelog.json in the project: --notes replaces this version's, or write them there
first and leave --notes out. The release dates the entry, then commits and pushes changelog.json to main.

One-time setup: npx wrangler login, then npx wrangler r2 bucket create prism-achievers-downloads
To bump the version: APP_VERSION in prism/app/tray.py, rebuild, then run this.

Signing (release_sig.py): each release is signed with a private key that stays on this PC, and the app
installs only releases signed with it. Once, before building:
    python packaging/release.py --make-key           creates the key (outside the project) and writes its
                                                 public half into release_key.py: commit that, then build
Keep a copy of the key file somewhere safe and offline (a USB stick): without it, no update can reach the
installed apps again. --key PATH (or PRISM_RELEASE_KEY) uses a key kept elsewhere, like on that USB stick.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = Path("prism") / "app" / "release_key.py"     # the public key built into the app
BUCKET = "prism-achievers-downloads"
DEFAULT_KEY = Path.home() / ".prism-achievers" / "release-signing.key"
sys.path.insert(0, str(ROOT))
from prism.app import release_sig  # noqa: E402


def server_dir() -> Path:
    """The website's server folder, where wrangler (and its login) lives: this repository is app/ inside the
    website's repository."""
    for d in (ROOT.parent / "server", ROOT / "server"):
        if (d / "wrangler.jsonc").is_file():
            return d
    raise SystemExit("Release from the website's repository: this one should be its app/ folder.")


def art_missing(root: Path = ROOT) -> list[str]:
    """What a release would lack if it was built without the art (pack_assets.py): its sounds and badges."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import pack_assets
    sounds = root / "build_assets" / "sounds"
    missing = [f"sounds/{n}.wav" for n in pack_assets.SOUND_FILES if not (sounds / f"{n}.wav").is_file()]
    if not list((root / "build_assets" / "sets" / "icons").glob("*/*.webp")):
        missing.append("the badges")
    return missing


def key_path(arg: str | None) -> Path:
    return Path(arg or os.environ.get("PRISM_RELEASE_KEY") or DEFAULT_KEY)


def built_in_key(root: Path = ROOT) -> str:
    """The public key in release_key.py (what the apps built from it check), or ""."""
    m = re.search(r'^PUBLIC_KEY = "([0-9a-f]*)"', (root / KEY_FILE).read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def make_key(path: Path, root: Path = ROOT) -> str:
    """A new signing key: the private half into `path` (never overwritten), the public half into release_key.py."""
    if path.exists():
        raise SystemExit(f"{path} already exists: a second key would lock out the apps that know the first one.")
    if built_in_key(root):
        raise SystemExit("release_key.py already has a public key: the apps out there check that one. "
                         "Use its private key (--key PATH).")
    seed = os.urandom(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(seed.hex() + "\n", encoding="ascii")
    pub = release_sig.public_key(seed).hex()
    f = root / KEY_FILE
    f.write_text(re.sub(r'^PUBLIC_KEY = "[0-9a-f]*"', f'PUBLIC_KEY = "{pub}"', f.read_text(encoding="utf-8"), flags=re.M),
                 encoding="utf-8")
    return pub


def signature(info: dict, path: Path, root: Path = ROOT) -> str | None:
    """The release's signature (hex), or None when no key is built into the app yet (it then isn't needed)."""
    pub = built_in_key(root)
    if not pub:
        return None
    try:
        seed = bytes.fromhex(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        raise SystemExit(f"The signing key isn't at {path}: plug in the drive it's on and pass --key PATH.")
    if release_sig.public_key(seed).hex() != pub:
        raise SystemExit(f"{path} isn't the key release_key.py was made from: the apps would refuse this release.")
    msg = release_sig.message(info["version"], info["file"], info["sha256"], info["size"])
    return release_sig.sign(seed, msg).hex()


def app_version() -> str:
    m = re.search(r'^APP_VERSION = "([^"]+)"', (ROOT / "prism" / "app" / "tray.py").read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit("APP_VERSION not found in prism/app/tray.py")
    return m.group(1)


def _vkey(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v))


def changelog_for(version: str, notes: list[str], today: str, path: Path | None = None) -> tuple[dict, list[str]]:
    """Adds or updates this version in changelog.json (notes given win; the date is set once) and saves it.
    Returns (the public list: versions up to this one, newest first; this version's notes)."""
    path = path or ROOT / "changelog.json"
    log = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"versions": []}
    entry = next((e for e in log["versions"] if e["version"] == version), None)
    if entry is None:
        entry = {"version": version, "date": None, "notes": []}
        log["versions"].append(entry)
    if notes:
        entry["notes"] = notes
    if not entry["notes"]:
        raise SystemExit(f"No notes for {version}: add them to changelog.json, or pass --notes \"...\".")
    entry["date"] = entry.get("date") or today
    log["versions"].sort(key=lambda e: _vkey(e["version"]), reverse=True)
    path.write_text(json.dumps(log, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    public = [e for e in log["versions"] if _vkey(e["version"]) <= _vkey(version) and e.get("date")]
    return {"versions": public}, entry["notes"]


def put(key: str, path: Path, local: bool, content_type: str) -> None:
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        raise SystemExit("npx (Node.js) was not found: install Node.js, then run this again.")
    cmd = [npx, "wrangler", "r2", "object", "put", f"{BUCKET}/{key}", "--file", str(path),
           "--content-type", content_type, "--local" if local else "--remote"]
    if local:
        cmd += ["--persist-to", ".wrangler/state"]
    print(" ".join(cmd[1:]))
    subprocess.run(cmd, cwd=server_dir(), check=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--notes", action="append", default=[], help="a line about what's new (repeat for more); "
                    "kept in changelog.json and shown on the Download page")
    ap.add_argument("--local", action="store_true", help="the local test server (npm run dev) instead of the live site")
    ap.add_argument("--file", help="a different installer than dist/PrismAchieversSetup-<version>.exe")
    ap.add_argument("--key", help=f"the signing key file (default: PRISM_RELEASE_KEY, or {DEFAULT_KEY})")
    ap.add_argument("--make-key", action="store_true", help="create the signing key, once (see above)")
    args = ap.parse_args(argv)

    if args.make_key:
        path = key_path(args.key)
        pub = make_key(path)
        print(f"Signing key created: {path}\nIts public half is in release_key.py ({pub[:16]}...): commit it, then build.")
        print("Now copy the key file somewhere safe and offline (a USB stick). Never commit it or share it.")
        return 0

    if args.file:                           # a given installer: its version is in its name
        exe = Path(args.file)
        m = re.fullmatch(r"PrismAchieversSetup-([0-9][0-9.]*)\.exe", exe.name)
        if not m:
            raise SystemExit(f"{exe.name}: expected PrismAchieversSetup-<version>.exe")
        version = m.group(1)
    else:
        version = app_version()
        exe = ROOT / "dist" / f"PrismAchieversSetup-{version}.exe"
    if not exe.is_file():
        raise SystemExit(f"{exe} not found: run packaging\\build_app.bat first.")
    if not args.file and (lacking := art_missing()):
        raise SystemExit(f"This build has no art ({', '.join(lacking[:3])}...): build it inside the website's "
                         "repository, where the badges and sounds are.")
    data = exe.read_bytes()
    now = datetime.now(timezone.utc)
    public, notes = changelog_for(version, [n.strip() for n in args.notes if n.strip()], now.strftime("%Y-%m-%d"))
    latest = {"version": version, "file": exe.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
              "notes": "\n".join(notes), "published": now.isoformat(timespec="seconds")}
    sig = signature(latest, key_path(args.key))     # before anything is uploaded: no key, no release
    if sig:
        latest["sig"] = sig
    else:
        print("Not signed: release_key.py has no key yet (python packaging/release.py --make-key).")
    print(f"Releasing {exe.name}: {len(data) / 1e6:.1f} MB, sha256 {latest['sha256'][:16]}...{' signed.' if sig else ''}")
    put(exe.name, exe, args.local, "application/vnd.microsoft.portable-executable")
    with tempfile.TemporaryDirectory() as d:
        c = Path(d) / "changelog.json"
        c.write_text(json.dumps(public, indent=1, ensure_ascii=False), encoding="utf-8")
        put("changelog.json", c, args.local, "application/json")
        f = Path(d) / "latest.json"
        f.write_text(json.dumps(latest, indent=1), encoding="utf-8")
        put("latest.json", f, args.local, "application/json")
    print(f"Done: {version} is live. Installed apps pick it up within 6 hours (or at their next start).")
    if not args.local and not commit_changelog(version):
        return 1              # live, but git has a step left: printed above
    return 0


def commit_changelog(version: str, root: Path = ROOT) -> bool:
    """Commits the dated changelog.json and pushes it to main, so there's nothing left to do by hand. Only that file:
    anything else changed in the project is left alone. Works on a detached checkout too (the app as the website
    repository's submodule), then moves the website's pointer to the new commit. Running it again finishes a push that
    failed. Returns False, after saying what to run instead, if anything is left undone."""
    def git(*a):
        return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True)
    message = f"Release {version}"
    try:
        if git("status", "--porcelain", "--", "changelog.json").stdout.strip():
            ok = git("commit", "-m", message, "--", "changelog.json").returncode == 0
        else:                                            # committed already: pushed too?
            git("fetch", "-q", "origin", "main")
            ok = True
        unpushed = (git("log", "-1", "--format=%s").stdout.strip() == message
                    and git("merge-base", "--is-ancestor", "HEAD", "origin/main").returncode != 0)
        if ok and unpushed:
            ok = git("push", "origin", "HEAD:main").returncode == 0
        if (ok and git("symbolic-ref", "-q", "HEAD").returncode != 0
                and git("merge-base", "--is-ancestor", "main", "HEAD").returncode == 0):
            git("branch", "-f", "main", "HEAD")          # keep the local main in step, never past its own commits
    except OSError:
        ok = False
    print("changelog.json committed and pushed." if ok
          else f'Commit changelog.json yourself: git commit -m "{message}" changelog.json, '
               "then git push origin HEAD:main")
    return ok and bump_parent(version, root)


def bump_parent(version: str, root: Path = ROOT) -> bool:
    """When the app is a submodule of another repository, commits its new pointer there (only that) and pushes.
    Running it again finishes a push that failed. Nothing to do (not a submodule): True."""
    parent = root.parent
    if not (parent / ".gitmodules").is_file() or not (root / ".git").is_file():
        return True
    def git(*a):
        return subprocess.run(["git", *a], cwd=parent, capture_output=True, text=True)
    name, message = root.name, f"{root.name}: Release {version}"
    try:
        ok = True
        if git("status", "--porcelain", "--", name).stdout.strip():
            ok = git("commit", "-m", message, "--", name).returncode == 0
        if ok and git("log", "-1", "--format=%s").stdout.strip() == message:
            ok = git("push").returncode == 0             # up to date already: git says so and succeeds
    except OSError:
        ok = False
    print(f"{parent.name} now points at the release." if ok
          else f'In {parent}: git commit -m "{message}" {name}, then git push')
    return ok


if __name__ == "__main__":
    sys.exit(main())
