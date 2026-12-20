# SPDX-License-Identifier: GPL-3.0-or-later
"""A tiny fake 'game' for trying the live tracker.

It keeps player stats in memory behind a pointer, just like a real game, and
moves them to a new address halfway through (like a respawn or level load) so
you can see pointer chains keep working.

Try it:
    python -m prism tracker launch demo -- python tools/demo_game.py
"""

import ctypes
import random
import sys
import tempfile
import time
from pathlib import Path

ADDRESS_FILE = Path(tempfile.gettempdir()) / "achievement_demo_address.txt"


class Player(ctypes.Structure):
    _fields_ = [
        ("kills", ctypes.c_uint32),       # offset 0x0
        ("hp", ctypes.c_int32),           # offset 0x4
        ("level", ctypes.c_uint32),       # offset 0x8
        ("boss_defeated", ctypes.c_uint8),  # offset 0xC
    ]


def main(speed: float = 1.0) -> None:
    keep = []  # keep old structs alive so the pointer move is a real move
    player = Player(kills=0, hp=100, level=1, boss_defeated=0)
    root = ctypes.c_void_p(ctypes.addressof(player))  # the "static" pointer
    ADDRESS_FILE.write_text(hex(ctypes.addressof(root)))
    tick = 0.4 / speed

    def say(msg):
        print(f"  [game] {msg}", flush=True)

    say("Game started. You wake up in a field...")
    time.sleep(tick * 3)
    for wave in range(1, 5):
        for _ in range(4):
            player.kills += 1
            player.hp = max(5, player.hp - random.randint(5, 15))
            if player.kills % 3 == 0:
                player.level += 1
                say(f"Level up! LV {player.level}")
            say(f"Enemy down. Kills: {player.kills}, HP: {player.hp}")
            time.sleep(tick)
        if wave == 2:
            # Level load: stats move to a new address; only the root pointer is updated.
            keep.append(player)
            player = Player(kills=player.kills, hp=100, level=player.level, boss_defeated=0)
            root.value = ctypes.addressof(player)
            say("Entering the castle (stats moved in memory, pointer updated)")
            time.sleep(tick * 2)
    say("The boss appears!")
    player.hp = 8
    say(f"Barely alive... HP {player.hp}")
    time.sleep(tick * 4)  # held long enough for a twice-a-second check to see it
    player.boss_defeated = 1
    say("Boss defeated! Thanks for playing.")
    time.sleep(tick * 4)
    ADDRESS_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 1.0)
