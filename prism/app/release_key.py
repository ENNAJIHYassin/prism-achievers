# SPDX-License-Identifier: GPL-3.0-or-later
"""The public half of the release signing key (release_sig.py): the app installs only updates signed with it.

Written by `python tools/release.py --make-key`, once. Empty: this build checks only the checksum, as before.
"""
PUBLIC_KEY = "57bf63ca3296f352395877554c9507ccab55d7e944d3b7087b2e9e1c0f432774"
