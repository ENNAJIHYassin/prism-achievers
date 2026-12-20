# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads TrackMania Nations/United Forever replays (.Replay.Gbx), read-only, pure Python.

What a replay gives us, all of it written by the game itself the moment you cross the finish line:
  * the header: which track (its uid), the driver's login, the best time, respawns, and whether the
    game marks the run valid ("validable")
  * the inputs: every press and release of gas, brake, left and right, timed to the 1/100 s
    (chunk 0x03092019, "control entries")
  * the ghost: one sample of the car every 100 ms (chunk 0x0303F005, zlib): position, speed, and a
    ground-contact flag per wheel

Layout notes, checked on the 65 author replays that ship with the game and on real autosaves:
  * the .Gbx body is LZO1X compressed (lzo1x_decompress below)
  * a ghost sample is 61 bytes: position (3 floats) at 0, speed at 18 as int16 = 1000 * ln(m/s)
    (-32768 = standing still), and the four wheels' ground contact at byte 58 bit 7 and byte 59
    bits 1, 3, 5: all four clear means the car is in the air. Checked against free fall (the car
    drops at a steady ~24.5 m/s^2 exactly when all four are clear) and the speed against the
    speedometer (275 km/h read on screen, 275.0 decoded, 277 from the positions)
  * input times count from 100000 (the race start, "_FakeIsRaceRunning")
"""
from __future__ import annotations

import math
import re
import struct
import zlib
from pathlib import Path

RACE_START = 100000
SAMPLE_SIZE = 61
GHOST_CHUNK = 0x0303F005
CONTROLS_CHUNK = 0x03092019
_HEADER = re.compile(rb'<header type="replay"[^>]*>.*?</header>', re.S)
_ATTR = re.compile(rb'(\w+)="([^"]*)"')


class GbxError(ValueError):
    pass


def lzo1x_decompress(src: bytes, out_len: int) -> bytes:
    out = bytearray()
    ip, n = 0, len(src)

    def length(t: int, bits: int) -> int:
        nonlocal ip
        if t == 0:
            t = bits
            while src[ip] == 0:
                t += 255
                ip += 1
            t += src[ip]
            ip += 1
        return t

    state = 0
    if src and src[0] > 17:
        t = src[0] - 17
        ip = 1
        out += src[ip:ip + t]
        ip += t
        state = 4 if t >= 4 else t
    while ip < n:
        t = src[ip]
        ip += 1
        if t < 16:
            if state == 0:                       # a run of literals
                t = length(t, 15) + 3
                out += src[ip:ip + t]
                ip += t
                state = 4
                continue
            if state == 4:
                dist, ln = 1 + 0x800 + (t >> 2) + (src[ip] << 2), 3
            else:
                dist, ln = 1 + (t >> 2) + (src[ip] << 2), 2
            ip += 1
        elif t >= 64:
            dist, ln = 1 + ((t >> 2) & 7) + (src[ip] << 3), (t >> 5) + 1
            ip += 1
        elif t >= 32:
            ln = length(t & 31, 31) + 2
            dist = 1 + (src[ip] >> 2) + (src[ip + 1] << 6)
            ip += 2
        else:
            ln = length(t & 7, 7) + 2
            dist = ((t & 8) << 11) + (src[ip] >> 2) + (src[ip + 1] << 6)
            ip += 2
            if dist == 0:
                break                            # end of stream
            dist += 0x4000
        start = len(out) - dist
        if start < 0:
            raise GbxError("lzo: bad back-reference")
        for i in range(ln):
            out.append(out[start + i])
        s = src[ip - 2] & 3
        if s:
            out += src[ip:ip + s]
            ip += s
        state = s
    if len(out) != out_len:
        raise GbxError(f"lzo: {len(out)} bytes, expected {out_len}")
    return bytes(out)


def read_body(data: bytes) -> bytes:
    if data[:3] != b"GBX":
        raise GbxError("not a .Gbx file")
    p = 5
    fmt = data[p:p + 4]
    p += 4
    p += 4                                       # class id
    hlen, = struct.unpack_from("<I", data, p)
    p += 4 + hlen
    p += 4                                       # node count
    refs, = struct.unpack_from("<I", data, p)
    p += 4
    if refs:
        raise GbxError("replays with external references aren't supported")
    if fmt[2:3] == b"C":
        ulen, clen = struct.unpack_from("<II", data, p)
        return lzo1x_decompress(data[p + 8:p + 8 + clen], ulen)
    return data[p:]


def header(data: bytes) -> dict:
    m = _HEADER.search(data[:8192])
    if not m:
        raise GbxError("no replay header")
    attrs = {k.decode(): v.decode("latin1") for k, v in _ATTR.findall(m.group(0))}
    # The driver's login sits just before the XML: <len><login><len><login/ip:port>.
    login = None
    before = data[:m.start()]
    hit = re.search(rb"([\x01-\x40])\x00\x00\x00([\w.\-]{1,64})([\x01-\x60])\x00\x00\x00\2/", before)
    if hit:
        login = hit.group(2).decode("latin1")
    return {"uid": attrs.get("uid"), "best": int(attrs.get("best", "-1")), "respawns": int(attrs.get("respawns", "0")),
            "valid": attrs.get("validable") == "1", "login": login}


def controls(body: bytes) -> tuple[int, list[tuple[int, str, int]]]:
    """(duration, [(time, input name, value)]). Duration 0 means the replay has no input data."""
    i = body.find(struct.pack("<I", CONTROLS_CHUNK))
    if i < 0:
        return 0, []
    p = i + 4
    dur, = struct.unpack_from("<i", body, p)
    p += 4
    if dur == 0:
        return 0, []
    p += 4
    n, = struct.unpack_from("<I", body, p)
    p += 4
    names = []
    for _ in range(n):
        idx, = struct.unpack_from("<I", body, p)
        p += 4
        if idx & 0x3FFFFFFF == 0 and idx & 0xC0000000:
            ln, = struct.unpack_from("<I", body, p)
            p += 4
            names.append(body[p:p + ln].decode("latin1"))
            p += ln
        else:
            names.append("")
    m, = struct.unpack_from("<I", body, p)
    p += 8
    events = []
    for _ in range(m):
        t, c, v = struct.unpack_from("<iBI", body, p)
        p += 9
        events.append((t, names[c] if c < len(names) else "", v))
    return dur, events


def ghost(body: bytes, finish_ms: int) -> list[bytes]:
    i = body.find(struct.pack("<I", GHOST_CHUNK))
    if i < 0:
        return []
    ulen, clen = struct.unpack_from("<II", body, i + 4)
    d = zlib.decompress(body[i + 12:i + 12 + clen])
    period, = struct.unpack_from("<I", d, 12)
    size, = struct.unpack_from("<I", d, 20)
    if period != 100 or size % SAMPLE_SIZE:
        raise GbxError(f"unexpected ghost layout (period {period}, {size} bytes)")
    count = min(size // SAMPLE_SIZE, finish_ms // period + 1)
    return [d[24 + k * SAMPLE_SIZE:24 + (k + 1) * SAMPLE_SIZE] for k in range(count)]


def in_air(sample: bytes) -> bool:
    return not ((sample[58] >> 7) & 1 or (sample[59] >> 1) & 1 or (sample[59] >> 3) & 1 or (sample[59] >> 5) & 1)


def speed_kmh(sample: bytes) -> float:
    raw, = struct.unpack_from("<h", sample, 18)
    return 0.0 if raw == -32768 else math.exp(raw / 1000) * 3.6


def _signed(v: int) -> int:
    return v - (1 << 32) if v & 0x80000000 else v


def judge_inputs(racing: list[tuple[int, str, int]]) -> tuple[bool, bool, bool, bool]:
    """(gas pressed, gas let go, braked, steered left) during the race, keyboard or gamepad.
    Gamepad axes are signed, 65536 = full: Gas is one axis for both pedals (below 0 brakes), Steer
    below 0 is left."""
    on = [(t, c, v) for t, c, v in racing if t >= RACE_START]
    gas_pressed = any(c in ("Accelerate", "Gas", "AccelerateReal") and v for t, c, v in racing)
    # Letting go of the gas once the race is on: a keyboard release, or a gamepad trigger below 90 %.
    gas_released = any((c == "Accelerate" and v == 0) or
                       (c in ("Gas", "AccelerateReal") and _signed(v) < 0.9 * 65536) for t, c, v in on)
    braked = any((c in ("Brake", "BrakeReal") and v) or (c == "Gas" and _signed(v) < 0) for t, c, v in on)
    steered_left = any((c == "SteerLeft" and v) or (c == "Steer" and _signed(v) < 0) for t, c, v in on)
    return gas_pressed, gas_released, braked, steered_left


def read_replay(path: Path | str) -> dict:
    """Everything the achievements need from one replay."""
    data = Path(path).read_bytes()
    h = header(data)
    body = read_body(data)
    dur, events = controls(body)
    finish = RACE_START + h["best"]
    racing = [(t, c, v) for t, c, v in events if t < finish]
    gas_pressed, gas_released, braked, steered_left = judge_inputs(racing)
    samples = ghost(body, h["best"]) if h["best"] > 0 else []
    jumps, run = [], 0
    for s in samples + [b""]:
        if s and in_air(s):
            run += 1
        elif run:
            jumps.append(run / 10)
            run = 0
    return {**h,
            "inputs": bool(events),
            # The input list lasts exactly as long as the run: a header edited by hand won't match.
            "consistent": dur == 0 or dur == h["best"],
            "gas_full": gas_pressed and not gas_released,
            "braked": braked,
            "steered_left": steered_left,
            "longest_air": max(jumps, default=0.0),
            "air_total": round(sum(j for j in jumps if j >= 1.0), 1),
            "top_kmh": round(max((speed_kmh(s) for s in samples), default=0.0), 1)}
