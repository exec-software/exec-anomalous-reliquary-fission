# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Read the guest's BIOS keystroke log from the live viewer on private Xvfb."""

import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from startup_smoke import click, wait_panel, xdo


def keystrokes(image):
    # typing_guest.s paints 40 stripes. Decode the six-bit VGA DAC channels
    # at their centers, retaining scan codes for extended keys without ASCII.
    result = []
    for row in range(40):
        rgb = image.getpixel((image.width // 2, image.height * (2 * row + 1) // 80))
        if row == 0:
            if rgb != (255, 255, 255):
                return None
        elif rgb == (0, 0, 0):
            break
        else:
            r, g, b = (channel >> 2 for channel in rgb)
            if b < 48:
                return None
            word = r | (g << 6) | ((b & 15) << 12)
            result.append(word & 255 or word)
    return result


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run this test only through desk-smoke.sh on its private X server.")
    command = [launcher, "--json", "desk", base / "typing.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        frame = panel.parent / "screen" / "preview.png"
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)
        expected = []

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait_view(view, *, stopped=False):
            # Let two new frames reach the window before checking for extra
            # keys. Never retry input just because the display is behind.
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + 10
            observed = current = None
            while time.monotonic() < deadline and desk.poll() is None:
                current = fields()
                if current[5:7] != ["running", "none"] or current[10:12] != guest[10:12]:
                    raise RuntimeError(f"Unexpected guest state while typing: {current}")
                if view != "desk" and not stopped and current[8] == "typing-stopped":
                    raise RuntimeError("The desk reported a missed keystroke.")
                if current[13] == view and (view in ("preview", "desk") or int(current[15]) >= target):
                    observed = keystrokes(ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB"))
                    if view == "desk":
                        if not frame.exists() and observed is None:
                            return
                    elif (observed == expected and (view != "typing" or current[8] == "-")
                          and (not stopped or current[8] == "typing-stopped")):
                        return
                time.sleep(0.04)
            raise RuntimeError(f"Expected {view} with BIOS keys {expected}, saw {observed} on {current}.")

        def deny(action):
            desk.stdin.write((action + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Expected refusal for {action}.")

        def arm():
            click(screen, width * 139 // 1000, height * 846 // 1000)
            wait_view("typing")

        xdo("key", "v")
        wait_view("preview")
        xdo("key", "a")
        wait_view("watch")
        deny("typing")
        xdo("key", "m", "Return")
        wait_view("watch")
        arm()
        current = fields()
        press = f"press 1 {current[15]} 97 0"
        for action in ("guest-type", press, current[0] + " " + press, "pause"):
            deny(action)
        # No waits between letters for guest frames or host acknowledgements.
        xdo("key", "--delay", "35", *"helppqvak")
        expected.extend(b"helppqvak")
        wait_view("typing")
        xdo("key", "--delay", "45", "space", "shift+a", "shift+1", "shift+slash", "5", "0",
            "BackSpace", "Tab", "Return")
        expected.extend(b" A!?50\b\t\r")
        wait_view("typing")
        xdo("key", "Up", "Down", "Left", "Right")
        expected.extend((0x4800, 0x5000, 0x4B00, 0x4D00))
        wait_view("typing")
        xdo("key", "ctrl+c", "alt+n", "super+b")
        xdo("keydown", "z")
        try:
            time.sleep(1.1)  # Hold past X11's repeat delay.
        finally:
            xdo("keyup", "z")
        expected.extend(b"z")
        wait_view("typing")
        xdo("key", "Escape", "m", "Return")
        wait_view("watch")
        arm()
        xdo("key", "x")
        expected.extend(b"x")
        wait_view("typing")
        # X11 None and immediate regain in one command. The first key after
        # focus returns must stay local, even before the next panel refresh.
        xdo("windowfocus", "0", "windowfocus", screen, "key", "b")
        wait_view("watch")
        xdo("key", "v", "p", "q", "Return")
        wait_view("watch")
        arm()
        # An unsupported key stops the batch. Do not submit partial input
        # or treat the following letters as power or view shortcuts.
        xdo("key", "F2", "Return", "v", "p", "q")
        wait_view("watch", stopped=True)
        xdo("key", "Escape")
        wait_view("desk")
        xdo("key", "v")
        wait_view("preview")
        xdo("key", "a")
        wait_view("watch")
        arm()
        xdo("key", "y")
        expected.extend(b"y")
        wait_view("typing")
        click(screen, width * 861 // 1000, height * 846 // 1000)
        wait_view("desk")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, width * 632 // 1000, height * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified BIOS typing, modifier and repeat filtering, focus loss, Escape and request isolation.")
