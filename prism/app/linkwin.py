# SPDX-License-Identifier: GPL-3.0-or-later
"""The "Link this PC" window: stays on screen with the code until the PC is linked (or the code expires).

The app starts it as its own process (PrismAchievers.exe --link-window CODE URL SECONDS) and closes it
once the website says the PC is linked. A notification disappears after a few seconds; this doesn't.
"""
from __future__ import annotations

import sys
import webbrowser

BG, CARD, INK, MUTED = "#141924", "#272F42", "#ffffff", "#aab3c5"


def main(argv: list[str]) -> int:
    code, url = argv[0], argv[1]
    seconds = int(argv[2]) if len(argv) > 2 else 600
    import tkinter as tk
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    root.title("Link this PC · Prism Achievers")
    root.configure(bg=BG)
    root.resizable(False, False)
    scale = root.winfo_fpixels("1i") / 96
    px = lambda n: int(n * scale)                                    # noqa: E731
    try:
        from PIL import ImageTk
        from prism.ui import brand
        icon = ImageTk.PhotoImage(brand.app_icon(px(64)))
        root.iconphoto(True, icon)
    except Exception:
        icon = None

    pad = tk.Frame(root, bg=BG, padx=px(28), pady=px(24))
    pad.pack()
    top = tk.Frame(pad, bg=BG)
    top.pack(anchor="w")
    if icon:
        tk.Label(top, image=icon, bg=BG).pack(side="left", padx=(0, px(14)))
    tk.Label(top, text="Link this PC", bg=BG, fg=INK, font=("Segoe UI Semibold", 18)).pack(side="left")

    tk.Label(pad, text="Your browser opened prismachievers.com. Sign in through Steam there and click\n"
                       "\"Link this PC\". Check that the site shows this code:",
             bg=BG, fg=MUTED, font=("Segoe UI", 10), justify="left").pack(anchor="w", pady=(px(16), px(10)))
    box = tk.Frame(pad, bg=CARD, padx=px(20), pady=px(12))
    box.pack(anchor="w")
    tk.Label(box, text=code, bg=CARD, fg=INK, font=("Consolas", 26, "bold")).pack()

    status = tk.Label(pad, text="Waiting for you to approve it…", bg=BG, fg=MUTED, font=("Segoe UI", 9))
    status.pack(anchor="w", pady=(px(14), 0))

    row = tk.Frame(pad, bg=BG)
    row.pack(anchor="e", pady=(px(18), 0), fill="x")
    btn = dict(font=("Segoe UI", 10), relief="flat", bd=0, padx=px(14), pady=px(6), cursor="hand2")
    tk.Button(row, text="Close", bg=CARD, fg=INK, activebackground="#343d54", activeforeground=INK,
              command=root.destroy, **btn).pack(side="right")
    tk.Button(row, text="Open the page again", bg="#2f86f6", fg="#ffffff", activebackground="#1f74e0",
              activeforeground="#ffffff", command=lambda: webbrowser.open(url), **btn).pack(side="right", padx=(0, px(8)))

    # In the middle of the screen, on top until it's done.
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{max(0, (root.winfo_screenwidth() - w) // 2)}+{max(0, (root.winfo_screenheight() - h) // 3)}")
    root.attributes("-topmost", True)
    root.after(seconds * 1000, root.destroy)                         # the code expired: the app says so
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
