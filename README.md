# Prism Achievers

Achievements for the PC games that never had them. The app watches a game while you play, read-only, and
pops each achievement the moment you earn it.

## What's where

| Folder | What's in it |
| --- | --- |
| `prism/` | The app, a Python package. Start with `prism/__main__.py` |
| `prism/app/` | The tray app, the "Link this PC" window, updates and their signatures |
| `prism/core/` | The tracker: set rules, unlocks, play trails, tiers and progress, syncing your unlocks |
| `prism/readers/` | What each game engine keeps where: GameMaker, Ren'Py, Fallout, Oblivion, TrackMania, Unreal |
| `prism/steam/` | Inside Steam: Steam-drawn popups, the achievements panel on a game's page, Big Picture |
| `prism/ui/` | The popups, the unlock sounds, the Prism Achievers mark |
| `prism/authoring/` | For making sets: finding where a game keeps a value |
| `sets/` | The achievement sets, one JSON file per game |
| `tools/` | Scripts that build sets from game data, probes for live readers, a demo game |
| `packaging/` | Building the Windows app and its installer, and releasing it |
| `scripts/` | Windows shortcuts for running from source |
| `tests/` | The tests, and small fake games in C that some of them build |

## The art isn't here

Badge pictures, sounds and logo pictures are kept out of this repository. Run from source, the app shows
popups without badges and plays a simple built-in chime instead of the unlock sounds.

## Run it from source

Tested with Python 3.13.

```bash
pip install -r requirements.txt
python -m prism                                                  # the tray app (Windows: scripts\run_app.bat)
python -m prism tracker launch demo -- python tools/demo_game.py   # a demo game, no real game needed
python -m prism tracker list                                     # every set, and how it's read
python -m prism popup --demo 8                                   # sample popups
```

`python -m prism tracker --help` lists the tracker's other commands: `watch`, `status`, `paths`,
`inspect`, `reset`, `sync`, and the set-making ones, `hunt` and `locate`.

## Tests

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
```

Some tests build tiny fake games in C and need a 32-bit compiler (`gcc-multilib` on Linux).

## Build the Windows app

`packaging\build_app.bat` builds the app and its installer (PyInstaller, then Inno Setup) into `dist\`.
Official releases are built with the art and signed: the app installs only updates signed with the key
in `prism/app/release_key.py`.

## Making a set

The set maker walks you through it, for a game you own: `python -m prism make-set` (Windows:
`scripts\make_set.bat`). It writes the achievements, finds the values their rules need in the running game,
tests them live while you play, checks for mistakes, and packs the set with its test reports. The set lists the
versions of the game it was tested on, and the app reads the game's memory only on those. Your sets are kept
in `Documents/Prism Achievers sets`, not in this project. It works for games whose values can be found that way;
others need a reader of their own, like those in `prism/readers/`.

`python -m prism make-set --check FILE` only checks a set file.

A finished set is one JSON file in `sets/`: the game, how to read it, and the rules for each achievement.
`python -m prism tracker hunt <game>` and `locate <game>` (or `scripts\run_hunt.bat`, `run_locate.bat`)
help find where a game keeps what a rule needs; `tools/` has the scripts that built the current sets.
Ideas and new sets are welcome as issues and pull requests.

## License

- Code: GNU General Public License, version 3 or later ([LICENSE](LICENSE)).
- Achievement sets in `sets/`: Creative Commons Attribution-ShareAlike 4.0 ([sets/LICENSE.md](sets/LICENSE.md)).
- The Prism Achievers name and logo: see [TRADEMARKS.md](TRADEMARKS.md).
- Libraries and fonts the app includes: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

By sending a pull request, you agree that your contribution is shared under these same terms.

Copyright (C) 2026 the Prism Achievers team.
