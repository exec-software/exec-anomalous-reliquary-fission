# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the reviewed display selection against real QEMU on private Xvfb."""

import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from startup_smoke import before_boot, click, wait_panel, window, xdo


def exercise(launcher, image, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Use the private X server created by desk-smoke.sh.")

    for mode in ("tablet", "shared", "relative"):
        with graphical([launcher, "open", image], base) as (process, screen):
            if mode == "shared":
                click(screen, 790, 540)  # Options
                click(screen, 1190, 310)  # 3D
                click(screen, 1190, 465)  # Clipboard
                xdo("key", "s")  # Starting is impossible inside the options page.
                before_boot(process, base)
                click(screen, 810, 650)
            elif mode == "relative":
                xdo("key", "g", "m", "Escape")
            else:
                # Moving away from the separate window clears every opt-in.
                xdo("key", "g", "m", "g", "c", "Return", "v", "v", "v")
            before_boot(process, base)
            xdo("key", "s")
            panel = wait_panel(process, base, "running")
            children = Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()
            programs = [Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") for pid in children]
            args, = [cmd for cmd in programs if b"-qmp" in cmd]
            helper = any(any(arg.endswith(b"/clipboard.py") for arg in cmd) for cmd in programs)
            tablet = mode != "relative"
            shared = mode == "shared"
            if ((b"usb-tablet,bus=input.0" in args) != tablet or (panel[16:17] == ["tablet"]) != tablet
                    or (b"virtio-vga-gl" in args) != shared or helper != shared
                    or (b"virtio-serial-pci,id=fission-serial" in args) != shared
                    or any(b"listen=" in arg for arg in args)
                    or b"grab-on-hover=off" not in args[args.index(b"-display") + 1]):
                raise RuntimeError(f"Unexpected console settings for {mode}.")
            live = window(process)
            xdo("windowraise", live, "windowfocus", live, "key", "q")
            wait_panel(process, base, "running", "end")
            click(live, 810, 616)
        print(f"Verified {mode} console and shutdown.")


if __name__ == "__main__":
    exercise(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
