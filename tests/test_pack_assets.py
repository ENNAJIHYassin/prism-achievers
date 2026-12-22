# SPDX-License-Identifier: GPL-3.0-or-later
"""The app's packed copy of the sets: small WebP badges, same achievements."""
import json
import tempfile
import unittest
from pathlib import Path

import pack_assets
import testart

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def _snr(src: Path, packed: Path) -> float:
    """Signal-to-noise of a packed sound against its source, in dB."""
    import math
    import struct
    import wave
    from prism.ui import adpcm
    with wave.open(str(src), "rb") as w:
        x = struct.unpack(f"<{w.getnframes() * w.getnchannels()}h", w.readframes(w.getnframes()))
    y = adpcm.decode(packed)[2]
    noise = sum((a - b) ** 2 for a, b in zip(x, y)) or 1
    return 10 * math.log10(sum(a * a for a in x) / noise)


class PackAssets(unittest.TestCase):
    def test_pack(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "games"
            r = pack_assets.pack(out=out, art=testart.fake_art() / "games")
            self.assertGreaterEqual(r["games"], 2)
            self.assertLess(r["icons_after"], r["icons_before"])
            self.assertFalse((out / "demo.json").exists())            # developer-only set left out
            src = json.loads((ROOT / "sets" / "undertale.json").read_text(encoding="utf-8"))
            packed = json.loads((out / "undertale.json").read_text(encoding="utf-8"))
            self.assertEqual([a["id"] for a in src["achievements"]], [a["id"] for a in packed["achievements"]])
            for a in packed["achievements"]:
                self.assertTrue(a["icon"].endswith(".webp"))
                self.assertTrue((out / a["icon"]).is_file())

    def test_no_art_packs_sets_without_badges_or_sounds(self):
        """Built from this repository alone: the sets still go in, badgeless, and no sounds."""
        with tempfile.TemporaryDirectory() as d:
            r = pack_assets.pack(out=Path(d) / "games", art=None, src=ROOT / "sets")
            self.assertGreaterEqual(r["games"], 2)
            packed = json.loads((Path(d) / "games" / "undertale.json").read_text(encoding="utf-8"))
            self.assertFalse(any(a.get("icon") for a in packed["achievements"]))
            self.assertEqual(pack_assets.pack_sounds(src=None, out=Path(d) / "sounds"), 0)

    def test_sounds(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "sounds"
            art = testart.fake_art() / "sounds"
            pack_assets.pack_sounds(src=art, out=out)
            names = sorted(p.stem for p in out.glob("*.wav"))
            self.assertEqual(names, sorted(pack_assets.SOUND_FILES))
            self.assertNotIn("bronze", names)
            for name in names:                       # compressed (all of them), and still the same sound
                src = art / f"{name}.wav"
                packed = out / f"{name}.wav"
                self.assertLess(packed.stat().st_size, src.stat().st_size / 3.5)
                if name in ("silver_rare", "master_close"):    # the two hardest to compress (pure Python: slow)
                    self.assertGreater(_snr(src, packed), 30)

    def test_adpcm_round_trip(self):
        """Odd lengths and mono come back whole: the last block is padded, the fact chunk keeps the length."""
        import math
        import struct
        import wave
        from prism.ui import adpcm
        with tempfile.TemporaryDirectory() as d:
            for ch, n in ((1, 1), (1, 3000), (2, 1017), (2, 2035)):
                src, dst = Path(d) / "s.wav", Path(d) / "a.wav"
                x = [int(12000 * math.sin(i / 9)) for i in range(n) for _ in range(ch)]
                with wave.open(str(src), "wb") as w:
                    w.setnchannels(ch); w.setsampwidth(2); w.setframerate(44100)
                    w.writeframes(struct.pack(f"<{len(x)}h", *x))
                adpcm.encode(src, dst)
                rate, c, y = adpcm.decode(dst)
                self.assertEqual((rate, c, len(y)), (44100, ch, len(x)))
                self.assertLess(max(abs(a - b) for a, b in zip(x, y)), 1500)

    def test_pillow_works_without_avif(self):
        """The build leaves out Pillow's AVIF module: everything the app does must still work."""
        import subprocess
        import sys
        games = testart.games_with_icons()
        code = ("import sys; sys.modules['PIL._avif'] = None; sys.modules['PIL.AvifImagePlugin'] = None\n"
                "import os, tempfile; t = os.path.join(tempfile.gettempdir(), '_t.webp')\n"
                "from pathlib import Path\n"
                "from PIL import Image, ImageDraw, ImageFont, ImageFilter\n"
                "from prism.ui import popup\nfrom prism.steam import panel as steam_panel\nfrom prism.core import tracker\n"
                f"tracker.GAMES_DIR = Path({str(games)!r})\n"
                "Image.open(tracker.GAMES_DIR / 'icons/undertale/ruins.png').convert('RGBA').save(t, 'WEBP')\n"
                "Image.open(t).load()\n"
                "popup.render({'title': 'X', 'points': 5, 'tier': 'master', 'game': 'G'}, 1.0)\n"
                "assert steam_panel.game_data('undertale')['items'][0]['icon']\n"
                "print('ok')")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "ok", out.stderr)


class BuildScript(unittest.TestCase):
    def test_every_data_file_is_packaged(self):
        """PyInstaller only takes the .py files by itself: any other file in prism/ needs its --add-data line."""
        bat = (ROOT / "packaging" / "build_app.bat").read_text(encoding="utf-8")
        data = [p.relative_to(ROOT) for p in sorted((ROOT / "prism").rglob("*"))
                if p.is_file() and p.suffix not in (".py", ".pyc")]
        self.assertTrue(data)
        for p in data:
            src, folder = str(p).replace("/", "\\"), str(p.parent).replace("/", "\\")
            self.assertIn(f'--add-data "{src};{folder}"', bat)


if __name__ == "__main__":
    unittest.main()
