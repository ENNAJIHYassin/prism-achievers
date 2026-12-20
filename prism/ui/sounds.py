# SPDX-License-Identifier: GPL-3.0-or-later
"""Plays the unlock sounds. They are one family, composed by compose_sounds.py (needs numpy) and
shipped as WAV files in sounds/: silver, gold, diamond, master_open and master_close (+ *_rare). Every tier is a
smaller version of the Master, built from the same chord, instruments and sparkle line.

If a file is missing, a simple fallback chime is synthesized here without numpy.
"""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

RATE = 44100
from prism import paths  # noqa: E402

SOUND_DIR = paths.SOUND_DIR
TIERS = ("silver", "gold", "diamond", "master")


def _note(freq: float, dur: float, vol: float = 0.5, bell: float = 1.0, decay: float = 4.0) -> list[float]:
    """A soft bell: a sine with a few inharmonic partials and an exponential decay."""
    n = int(RATE * dur)
    partials = [(1.0, 1.0), (2.0, 0.35 * bell), (3.01, 0.15 * bell), (4.2, 0.06 * bell)]
    out = []
    for i in range(n):
        t = i / RATE
        env = min(1.0, t / 0.006) * math.exp(-decay * t)
        s = sum(a * math.sin(2 * math.pi * freq * m * t) for m, a in partials)
        out.append(vol * env * s / 1.6)
    return out


def _mix(track: list[float], part: list[float], at: float) -> None:
    start = int(at * RATE)
    if len(track) < start + len(part):
        track.extend([0.0] * (start + len(part) - len(track)))
    for i, v in enumerate(part):
        track[start + i] += v


def _hz(semitones_from_a4: float) -> float:
    return 440.0 * 2 ** (semitones_from_a4 / 12)


# Note names as semitones from A4.
C5, D5, E5, F5, G5, A5, B5 = 3, 5, 7, 8, 10, 12, 14
C6, E6, G6, C7 = 15, 19, 22, 27


def compose(tier: str) -> list[float]:
    track: list[float] = []
    if tier == "silver":
        _mix(track, _note(_hz(E5), 0.6, 0.45, decay=6), 0.0)
        _mix(track, _note(_hz(A5), 0.9, 0.45, decay=5), 0.09)
    elif tier == "gold":
        for k, (n, at) in enumerate([(E5, 0.0), (A5, 0.08), (E6, 0.16)]):
            _mix(track, _note(_hz(n), 1.0, 0.42, bell=1.3, decay=4.5), at)
    elif tier == "diamond":
        for n, at in [(C5, 0.0), (E5, 0.07), (G5, 0.14), (C6, 0.21)]:
            _mix(track, _note(_hz(n), 1.3, 0.38, bell=1.4, decay=3.2), at)
        for n, at in [(E6, 0.32), (G6, 0.38), (C7, 0.44)]:      # shimmer
            _mix(track, _note(_hz(n), 0.8, 0.16, bell=0.6, decay=5), at)
    elif tier == "master":
        # rising run
        for i, n in enumerate([C5, D5, E5, G5, A5, C6]):
            _mix(track, _note(_hz(n), 0.5, 0.30, bell=1.2, decay=6), i * 0.075)
        # the chord swells and holds
        for n in (C5, E5, G5, C6):
            _mix(track, _note(_hz(n), 2.6, 0.30, bell=1.5, decay=1.3), 0.5)
        _mix(track, _note(_hz(C5 - 12), 2.6, 0.32, bell=0.8, decay=1.2), 0.5)   # low root for weight
        # sparkle on top
        for i, n in enumerate([C7, G6, E6, G6, C7, E6 + 12]):
            _mix(track, _note(_hz(n), 0.6, 0.10, bell=0.5, decay=6), 0.65 + i * 0.11)
    else:
        raise ValueError(tier)
    peak = max(abs(v) for v in track) or 1.0
    fade = int(0.05 * RATE)
    for i in range(fade):          # no click at the end
        track[-1 - i] *= i / fade
    return [0.425 * v / peak for v in track]       # half level: the first one was too loud


def write_wav(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, v)) * 32767)) for v in samples))


def sound_path(tier: str) -> Path:
    if tier in ("master", "master_rare"):
        tier = tier.replace("master", "master_open", 1)   # Master: master_open[_rare], then master_close
    if tier.endswith("_rare") and not (SOUND_DIR / f"{tier}.wav").exists():
        tier = tier[:-5]                  # no rare variant shipped: the normal sound
    p = SOUND_DIR / f"{tier}.wav"
    if p.exists() or tier == "master_close":
        return p                          # the composed family (compose_sounds.py), shipped as files
    # Not shipped (a build without the art): the simple chime made here. Master's is one sound, no close.
    write_wav(p, compose("master" if tier.startswith("master_") else tier))
    return p


def play(tier: str) -> None:
    """Play without waiting. Silent if no audio is available."""
    import subprocess
    import sys
    try:
        p = sound_path(tier)
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        else:
            for player in (["paplay"], ["aplay", "-q"], ["afplay"]):
                try:
                    subprocess.Popen(player + [str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
                except FileNotFoundError:
                    continue
    except Exception:
        pass


if __name__ == "__main__":
    print("The unlock sounds come with the official app; from source, a simple chime is made here.")
