# SPDX-License-Identifier: GPL-3.0-or-later
"""IMA ADPCM WAV files: the unlock sounds ship in this format, about 4x smaller than plain WAV.

Windows plays them with the same call as before (winsound.PlaySound) through its built-in IMA ADPCM codec,
so nothing else changes. Pure Python with no extra programs, so pack_assets.py works on any PC.

    encode(src, dst)   a 16-bit PCM WAV -> an IMA ADPCM WAV (the format Windows calls 0x0011)
    decode(path)       an IMA ADPCM WAV -> (rate, channels, list of int16 samples, interleaved); for the tests
"""
import struct
import wave
from pathlib import Path

STEPS = [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80,
         88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598,
         658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327,
         3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289,
         16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767]
INDEX = [-1, -1, -1, -1, 2, 4, 6, 8]
TAG = 0x0011


def _layout(channels: int) -> tuple[int, int]:
    """(bytes per block, samples per channel per block), as Windows' own encoder lays them out."""
    align = 512 * channels
    return align, (align - 4 * channels) * 2 // channels + 1


def _step(n: int, pred: int, idx: int) -> tuple[int, int]:
    """Apply one 4-bit code the way every decoder does."""
    s = STEPS[idx]
    d = s >> 3
    if n & 4:
        d += s
    if n & 2:
        d += s >> 1
    if n & 1:
        d += s >> 2
    pred = pred - d if n & 8 else pred + d
    pred = -32768 if pred < -32768 else 32767 if pred > 32767 else pred
    idx += INDEX[n & 7]
    return pred, 0 if idx < 0 else 88 if idx > 88 else idx


def _code(x: int, pred: int, idx: int) -> int:
    """The 4-bit code whose decoded value lands closest to x."""
    s = STEPS[idx]
    diff = x - pred
    n = 0
    if diff < 0:
        n, diff = 8, -diff
    if diff >= s:
        n |= 4
        diff -= s
    if diff >= s >> 1:
        n |= 2
        diff -= s >> 1
    if diff >= s >> 2:
        n |= 1
    return n


def _encode_channel(x: list[int], pred: int, idx: int) -> tuple[list[int], int, int]:
    codes = []
    for v in x:
        n = _code(v, pred, idx)
        pred, idx = _step(n, pred, idx)
        codes.append(n)
    return codes, pred, idx


def _first_index(x: list[int]) -> int:
    """The step size to start from: the one that follows the opening samples best (a sound that starts loud
    would otherwise take a few dozen samples to catch up)."""
    def err(idx: int) -> int:
        pred, e = x[0], 0
        for v in x[1:64]:
            n = _code(v, pred, idx)
            pred, idx = _step(n, pred, idx)
            e += (v - pred) ** 2
        return e
    return min(range(89), key=err)


def encode(src: Path, dst: Path) -> int:
    """Write dst; returns its size in bytes."""
    with wave.open(str(src), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"{src}: needs 16-bit PCM")
        ch, rate, frames = w.getnchannels(), w.getframerate(), w.getnframes()
        raw = w.readframes(frames)
    pcm = struct.unpack(f"<{frames * ch}h", raw)
    align, spb = _layout(ch)
    state = [[0, 0] for _ in range(ch)]          # predictor, step index (carried across blocks)
    blocks = []
    for start in range(0, frames, spb):
        block = bytearray()
        chans = []
        for c in range(ch):
            x = list(pcm[start * ch + c:(start + spb) * ch:ch])
            x += [x[-1]] * (spb - len(x))        # pad the last block (the fact chunk keeps the true length)
            first, idx = x[0], state[c][1] if start else _first_index(x)
            block += struct.pack("<hBB", first, idx, 0)
            codes, pred, idx = _encode_channel(x[1:], first, idx)
            state[c] = [pred, idx]
            chans.append(codes)
        for g in range(0, spb - 1, 8):           # 8 codes (4 bytes) per channel in turn, low nibble first
            for c in range(ch):
                k = chans[c][g:g + 8]
                block += bytes(k[i] | (k[i + 1] << 4) for i in range(0, 8, 2))
        assert len(block) == align
        blocks.append(bytes(block))
    data = b"".join(blocks)
    fmt = struct.pack("<HHIIHHHH", TAG, ch, rate, rate * align // spb, align, 4, 2, spb)
    body = (b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
            + b"fact" + struct.pack("<II", 4, frames)
            + b"data" + struct.pack("<I", len(data)) + data)
    Path(dst).write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    return len(body) + 8


def decode(path: Path) -> tuple[int, int, list[int]]:
    d = Path(path).read_bytes()
    chunks, i = {}, 12
    while i + 8 <= len(d):
        cid, n = d[i:i + 4], struct.unpack("<I", d[i + 4:i + 8])[0]
        chunks[cid] = d[i + 8:i + 8 + n]
        i += 8 + n + (n & 1)
    tag, ch, rate, _, align, _, _, spb = struct.unpack("<HHIIHHHH", chunks[b"fmt "][:20])
    if tag != TAG:
        raise ValueError(f"{path}: not IMA ADPCM")
    frames = struct.unpack("<I", chunks[b"fact"])[0]
    out = []
    data = chunks[b"data"]
    for b in range(0, len(data), align):
        blk = data[b:b + align]
        chans = []
        for c in range(ch):
            pred, idx, _ = struct.unpack("<hBB", blk[4 * c:4 * c + 4])
            chans.append([pred, idx, [pred]])
        pos = 4 * ch
        while pos < align:
            for c in range(ch):
                for byte in blk[pos:pos + 4]:
                    for n in (byte & 15, byte >> 4):
                        chans[c][0], chans[c][1] = _step(n, chans[c][0], chans[c][1])
                        chans[c][2].append(chans[c][0])
                pos += 4
        for k in range(spb):
            out.extend(chans[c][2][k] for c in range(ch))
    return rate, ch, out[:frames * ch]
