# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads a Ren'Py game's `persistent` file without Ren'Py.

The file is a zlib-compressed pickle (Python 2) of renpy.persistent.Persistent: every persistent
variable the game set, plus Ren'Py's own (`_seen_ever`: every label ever run; `_changed`: when each
field last changed). Ren'Py's classes aren't available here, so every object comes back as a
`Thing` whose attributes are its pickled state; lists, dicts and sets of Ren'Py's own "Revertable"
kinds become plain ones. Nothing in the file is ever executed: only plain data classes are built.

    p = read("persistent")
    p.get("playthrough"), "ch30_12" in p.seen
"""
from __future__ import annotations

import io
import pickle
import zlib
from pathlib import Path


class Thing:
    """Stand-in for any pickled object: its state becomes its attributes."""

    def __init__(self, *args, **kwargs):
        self._args = args

    def __setstate__(self, state):
        if isinstance(state, tuple) and len(state) == 2:          # (dict, slots)
            state = {**(state[0] or {}), **(state[1] or {})}
        if isinstance(state, dict):
            for k, v in state.items():
                setattr(self, k.decode("latin-1") if isinstance(k, bytes) else str(k), v)

    def __reduce_ex__(self, protocol):  # pragma: no cover - never pickled again
        raise TypeError("read-only")


def _kind(base):
    """A subclass of a builtin container that also accepts pickled state (RevertableList etc.)."""
    class K(base):
        def __setstate__(self, state):
            pass
    K.__name__ = base.__name__
    return K


_CONTAINERS = {"RevertableList": _kind(list), "RevertableDict": _kind(dict), "RevertableSet": _kind(set),
               "RevertableObject": Thing}
_SAFE = {("__builtin__", "set"): set, ("__builtin__", "frozenset"): frozenset, ("builtins", "set"): set,
         ("__builtin__", "object"): Thing, ("collections", "OrderedDict"): dict,
         ("collections", "defaultdict"): lambda *a: {},
         ("_codecs", "encode"): lambda s, enc="latin-1": s.encode(enc)}     # bytes as Python 3 pickles them


class _Unpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) in _SAFE:
            return _SAFE[(module, name)]
        if module == "copy_reg" and name == "_reconstructor":
            return lambda cls, base, state: cls() if isinstance(cls, type) else Thing()
        if name in _CONTAINERS:
            return _CONTAINERS[name]
        if module == "datetime":
            return lambda *a: None
        return type(name, (Thing,), {})


def _text(v):
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else v


def _plain(v):
    """bytes -> str inside lists, tuples, sets and dicts (Python 2 str values come back as bytes)."""
    if isinstance(v, bytes):
        return _text(v)
    if isinstance(v, (list, tuple)):
        return type(v)(_plain(x) for x in v) if not isinstance(v, list) else [_plain(x) for x in v]
    if isinstance(v, (set, frozenset)):
        return {_plain(x) for x in v}
    if isinstance(v, dict):
        return {_plain(k): _plain(x) for k, x in v.items()}
    return v


class Persistent:
    def __init__(self, obj):
        self._obj = obj
        seen = getattr(obj, "_seen_ever", None) or {}
        self.seen = {_text(k) for k in seen if isinstance(k, (str, bytes))}
        self.changed = {_text(k): v for k, v in (getattr(obj, "_changed", None) or {}).items()}

    def get(self, name: str, default=None):
        return _plain(getattr(self._obj, name, default))

    def fields(self) -> list[str]:
        return [k for k in vars(self._obj) if not k.startswith("_")]


def loads(data: bytes) -> Persistent:
    raw = zlib.decompress(data)
    obj = _Unpickler(io.BytesIO(raw), encoding="bytes").load()
    if not isinstance(obj, Thing):
        raise ValueError("not a Ren'Py persistent file")
    return Persistent(obj)


def read(path: str | Path) -> Persistent:
    return loads(Path(path).read_bytes())
