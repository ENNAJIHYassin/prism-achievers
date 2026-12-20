# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline-first upload of unlocks to the website.

Unlocks are written to disk the instant they happen (tracker.save_unlocks), with or without
internet. This module only uploads: a separate ledger (synced.json) records what the server has
confirmed, so anything unlocked but not in the ledger is still pending. Uploads are idempotent:
the server identifies an unlock by (game, achievement), so retrying can never create duplicates.

Configuration (written by "Link this PC" in the app), in the tracker's data folder:
    config.json  {"server": "https://example.org", "token": "<per-PC token>", "name": "...", "steam_id": "..."}
Without it, nothing is sent and every unlock simply stays pending.

Also here: the "Link this PC" calls (link_start / link_poll) and heartbeats, which tell the server
a game is being played so it can tie unlocks to a play session.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

CLIENT = "prism-achievers/0.1"
BATCH = 200
HEARTBEAT_SECONDS = 300          # while a game is tracked: one small write every 5 minutes
TRAIL_BATCH = 120                # trail points per check-in (one a minute: two hours' worth)
TRAIL_KEEP = 1000                # kept while offline, newest last
PERMANENT_REJECTIONS = {"unknown_achievement", "bad_time"}   # resending these can never succeed


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(p: Path, data) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(p)


def config(data_dir: Path) -> dict:
    return _read_json(data_dir / "config.json", {})


def save_config(data_dir: Path, cfg: dict) -> None:
    _write_json(data_dir / "config.json", cfg)


def unlink(data_dir: Path) -> None:
    """Forget this PC's link (unlocks stay on the PC and upload again after linking)."""
    try:
        (data_dir / "config.json").unlink()
    except OSError:
        pass


def forget_link(data_dir: Path, token: str) -> None:
    """The website no longer knows this PC's token (unlinked there, or the account was deleted): forget
    it, so the app offers "Link this PC" again. Only if it's still the same token (not a fresh link)."""
    if config(data_dir).get("token") == token:
        unlink(data_dir)


def _post(url: str, payload: dict, token: str | None = None, timeout: float = 10.0) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json", "User-Agent": CLIENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


def _get(url: str, token: str, timeout: float = 15.0) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers={"User-Agent": CLIENT, "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


def link_start(server: str, device_name: str) -> dict:
    """Ask the server for a link code. Returns device_code, user_code, verify_url, interval, expires_in."""
    status, data = _post(server.rstrip("/") + "/api/v1/link/start", {"device_name": device_name})
    if status != 200:
        raise OSError(data.get("error") or f"server answered {status}")
    return data


def link_poll(server: str, device_code: str) -> dict:
    """{"status": "pending" | "linked" | "expired", ...}; "linked" carries token, name and steam_id."""
    status, data = _post(server.rstrip("/") + "/api/v1/link/poll", {"device_code": device_code})
    if status not in (200, 410):
        raise OSError(data.get("error") or f"server answered {status}")
    return data


def heartbeat(data_dir: Path, game_id: str, env: dict | None = None, timeout: float = 10.0,
              trail: list | None = None) -> bool:
    """`env` is what integrity.snapshot saw around the game (cheat tools, mods), sent with the unlocks.
    The answer lists this game's unlocks the website made Casual (modes.py), saved for the tracker."""
    from prism.core import modes
    cfg = config(data_dir)
    if not cfg.get("server") or not cfg.get("token"):
        return False
    payload = {"game_id": game_id, "casual": modes.is_casual(data_dir, game_id)}
    if env is not None:
        payload["env"] = env
    if trail:
        payload["trail"] = trail              # proof of play: what the game showed, minute by minute
    try:
        status, reply = _post(cfg["server"].rstrip("/") + "/api/v1/heartbeat", payload,
                              token=cfg["token"], timeout=timeout)
    except (urllib.error.URLError, OSError, ValueError):
        return False
    if status == 401:
        forget_link(data_dir, cfg["token"])
    if status == 200 and isinstance(reply.get("casual"), list):
        modes.save_server_casual(data_dir, game_id, reply["casual"])
    return status == 200


def _sent(ledger_value, unlocked_at) -> bool:
    """Is this unlock (at this time) already on the server? The ledger keeps the unlock time it sent,
    so an unlock earned again (a Casual one, now Verified) goes up again."""
    v = str(ledger_value or "")
    return v.startswith("rejected") or v == f"sent {unlocked_at}"


def _owner(cfg: dict) -> str:
    """Which website and account the ledger's "sent" marks are for."""
    return f"{str(cfg.get('server', '')).rstrip('/')}|{cfg.get('steam_id', '')}"


def _ledger(data_dir: Path, cfg: dict) -> dict:
    """The ledger, if it belongs to the website and account this PC is linked to now. Linked to
    another one (a new account, or a test server before), nothing has been sent there yet: start
    over. Re-sending is harmless, the server ignores unlocks it already has."""
    ledger = _read_json(data_dir / "synced.json", {})
    if cfg.get("token") and ledger.get("_for") != _owner(cfg):
        return {"_for": _owner(cfg)}
    return ledger


def pending(data_dir: Path) -> list[dict]:
    """Every unlock on this PC that the server hasn't confirmed yet, oldest first."""
    ledger = _ledger(data_dir, config(data_dir))
    out = []
    for f in sorted(data_dir.glob("*.unlocks.json")):
        game = f.name[: -len(".unlocks.json")]
        for ach, info in _read_json(f, {}).items():
            key = f"{game}/{ach}"
            if not _sent(ledger.get(key), info.get("unlocked_at")):
                out.append({"key": key, "game_id": game, "achievement_id": ach,
                            "unlocked_at": info.get("unlocked_at"),
                            "unverified_rule": bool(info.get("unverified_rule")),
                            "casual": bool(info.get("casual")),
                            **({"proof": info["proof"]} if isinstance(info.get("proof"), dict) else {})})
    return sorted(out, key=lambda u: u["unlocked_at"] or "")


def upload(data_dir: Path, timeout: float = 10.0) -> tuple[int, str]:
    """Send pending unlocks. Returns (how many the server confirmed, status message)."""
    cfg = config(data_dir)
    todo = pending(data_dir)
    if not todo:
        return 0, "nothing to upload"
    if not cfg.get("server") or not cfg.get("token"):
        return 0, f"{len(todo)} unlock(s) waiting: this PC isn't linked to an account yet"
    done = 0
    ledger = _ledger(data_dir, cfg)
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        try:
            status, reply = _post(cfg["server"].rstrip("/") + "/api/v1/unlocks",
                                  {"client": CLIENT, "unlocks": [{k: u[k] for k in u if k != "key"} for u in batch]},
                                  token=cfg["token"], timeout=timeout)
        except (urllib.error.URLError, OSError, ValueError) as e:
            return done, f"offline or server unreachable ({getattr(e, 'reason', e)}); will retry"
        if status == 401:
            forget_link(data_dir, cfg["token"])
            return done, f"{len(todo)} unlock(s) waiting: this PC's link was removed; link it again"
        if status != 200:
            return done, f"server answered {status}; will retry"
        accepted = set(reply.get("accepted", []))
        refused = {r.get("key"): r.get("reason") for r in reply.get("rejected", [])
                   if r.get("reason") in PERMANENT_REJECTIONS}
        for u in batch:
            key = f"{u['game_id']}/{u['achievement_id']}"
            if key in accepted:
                ledger[u["key"]] = f"sent {u['unlocked_at']}"
                done += 1
            elif key in refused:
                ledger[u["key"]] = f"rejected: {refused[key]}"   # never resent
        _write_json(data_dir / "synced.json", ledger)
    return done, f"uploaded {done} unlock(s)"


class Uploader(threading.Thread):
    """Background retries: every minute while things are pending, backing off up to 30 minutes
    while offline. Never touches the unlock files, so it can't slow down or race the checks.
    Also sends heartbeats for the games the app is tracking (set_playing)."""

    def __init__(self, data_dir: Path, log=print, on_unlinked=None):
        """on_unlinked(): called once when the website forgets this PC (unlinked there, account deleted)."""
        super().__init__(daemon=True)
        self.data_dir, self.log, self.on_unlinked = data_dir, log, on_unlinked
        self.wake = threading.Event()
        self.last = ""
        self.playing: dict[str, float] = {}      # game id -> when its next heartbeat is due
        self.env_fns: dict = {}                  # game id -> what to report about its surroundings
        self.trail: dict[str, list] = {}         # game id -> trail points not sent yet (proof of play)
        self.flush: set[str] = set()             # games just closed: one last check-in with their trail
        self.lock = threading.Lock()

    def set_playing(self, game_id: str, playing: bool, env_fn=None) -> None:
        """env_fn: returns the integrity report sent with each heartbeat (see integrity.py)."""
        with self.lock:
            if playing:
                self.playing[game_id] = 0.0       # due now
                if env_fn:
                    self.env_fns[game_id] = env_fn
            else:
                self.playing.pop(game_id, None)
                self.env_fns.pop(game_id, None)
                if self.trail.get(game_id):
                    self.flush.add(game_id)       # the last minutes' trail still goes up
        self.wake.set()

    def add_trail(self, game_id: str, point: dict) -> None:
        """A trail point (tracker.trail_point): sent with the next check-in. Kept while offline, up to a cap."""
        with self.lock:
            pts = self.trail.setdefault(game_id, [])
            pts.append(point)
            del pts[:-TRAIL_KEEP]

    def _heartbeats(self) -> None:
        now = time.monotonic()
        unlocks_waiting = bool(pending(self.data_dir))
        with self.lock:
            # Due now; or with trail points waiting while an unlock is about to go up (its proof needs them);
            # or just closed, with trail points left.
            due = [g for g, t in self.playing.items() if t <= now or (unlocks_waiting and self.trail.get(g))]
            due += [g for g in self.flush if g not in due]
            self.flush.clear()
        for g in due:
            env = None
            fn = self.env_fns.get(g)
            if fn:
                try:
                    env = fn()
                except Exception as e:           # a report is a nice-to-have: never block the heartbeat
                    self.log(f"  (integrity check failed: {e})")
            with self.lock:
                points = list(self.trail.get(g, []))[:TRAIL_BATCH]
            ok = heartbeat(self.data_dir, g, env, trail=points)
            with self.lock:
                if ok and points:
                    left = self.trail.get(g, [])
                    del left[:len(points)]        # sent: the website has them
                if g in self.playing:
                    self.playing[g] = now + HEARTBEAT_SECONDS

    def run(self) -> None:
        delay = 5.0
        while True:
            self.wake.wait(delay)
            self.wake.clear()
            linked = bool(config(self.data_dir).get("token"))
            try:
                self._heartbeats()               # first, so unlocks land inside their session
                n, msg = upload(self.data_dir)
            except Exception as e:                       # never let sync take the tracker down
                n, msg = 0, f"sync error: {e}"
            if linked and not config(self.data_dir).get("token") and self.on_unlinked:
                try:
                    self.on_unlinked()
                except Exception:                        # noqa: BLE001
                    pass
            if msg != self.last and (n or "waiting" not in msg or not self.last):
                self.log(f"  (sync: {msg})")
            self.last = msg
            delay = 60.0 if (n or "retry" not in msg) else min(1800.0, max(60.0, delay * 2))

    def poke(self) -> None:
        """Try soon (e.g. right after an unlock)."""
        self.wake.set()


def _when(t) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def sync_now(data_dir: Path, timeout: float = 15.0) -> tuple[bool, str]:
    """"Sync my achievements now": ask the website what it has, compare with this PC, send what's
    missing (whatever the ledger says) and say how it went. Returns (all synced?, message)."""
    cfg = config(data_dir)
    if not cfg.get("server") or not cfg.get("token"):
        return False, "This PC isn't linked yet. Choose \"Link this PC\" first."
    try:
        status, reply = _get(cfg["server"].rstrip("/") + "/api/v1/device/unlocks", cfg["token"], timeout)
    except (urllib.error.URLError, OSError, ValueError):
        return False, "Couldn't reach Prism Achievers. Check your internet connection and try again."
    if status == 401:
        forget_link(data_dir, cfg["token"])
        return False, "This PC's link was removed on the website. Choose \"Link this PC\" to link it again."
    if status != 200:
        return False, f"Prism Achievers didn't answer properly (error {status}). Try again in a minute."
    online = {f"{u['game_id']}/{u['achievement_id']}": u for u in reply.get("unlocks", [])}

    ledger = _ledger(data_dir, cfg)
    local, missing = 0, []
    for f in sorted(data_dir.glob("*.unlocks.json")):
        game = f.name[: -len(".unlocks.json")]
        for ach, info in _read_json(f, {}).items():
            key = f"{game}/{ach}"
            if str(ledger.get(key, "")).startswith("rejected"):
                continue                       # not on the website (a set that isn't live): nothing to sync
            local += 1
            there = online.get(key)
            if there is None:
                missing.append(key)
            elif (not info.get("casual") and there.get("casual") and there.get("review") != "flagged"
                  and _when(info.get("unlocked_at")) > _when(there.get("unlocked_at"))):
                missing.append(key)            # Verified here, still Casual there: send the Verified one
    if not missing:
        return True, f"All synced up! Your {local} achievement(s) on this PC are on your profile."
    for key in missing:
        ledger.pop(key, None)                  # whatever the ledger says, the website doesn't have it
    _write_json(data_dir / "synced.json", ledger)
    done, msg = upload(data_dir, timeout=timeout)
    left = [k for k in missing if not str(_read_json(data_dir / "synced.json", {}).get(k, "")).startswith(("sent", "rejected"))]
    if left:
        return False, f"Sent {done} of {len(missing)} missing achievement(s); the rest will retry ({msg})."
    return True, f"Sent {done} missing achievement(s) to your profile. All synced up now!"
