# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Read actual wheel counters and the highlighted row from the guest viewer."""

import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from pointer_smoke import status_swatches
from startup_smoke import click, wait_panel, xdo


def counters(window):
    up, down, row = status_swatches(window, (96, 160, 224))
    if (up[2], down[2], row[1], row[2]) != (48, 49, 3, 50):
        return None
    return up[0] + 64 * up[1], down[0] + 64 * down[1], row[0]


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run only on the private display created by desk-smoke.sh.")
    command = [launcher, "--json", "desk", base / "wheel.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        data = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, w, h = (int(data[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        bounds = (left, top, left + w, top + h)
        initial = (0, 0, 16)

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def move(x=500, y=450):
            xdo("mousemove", "--window", screen, str(w * x // 1000), str(h * y // 1000))

        def button(x):
            click(screen, w * x // 1000, h * 846 // 1000)

        def wait(view, expected, notice=None, drag=None):
            # Require two more captures to expose stray or replayed events.
            target = int(fields()[15]) + 2
            end = time.monotonic() + 12
            state = actual = None
            while time.monotonic() < end and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Guest changed during wheel input: {state}")
                if (state[13] == view and state[8] != "pending" and (notice is None or state[8] == notice)
                        and (view in ("desk", "preview") or int(state[15]) >= target)):
                    window = ImageGrab.grab(bbox=bounds, xdisplay=display).convert("RGB")
                    actual = counters(window)
                    if drag is not None:
                        actual = actual, status_swatches(window, (288,))[0]
                    if actual == (expected if drag is None else (expected, drag)):
                        return
                time.sleep(.05)
            raise RuntimeError(f"Expected {view} {notice} {expected} drag={drag}, saw {actual} on {state}.")

        xdo("key", "v")
        wait("preview", initial)
        move()
        xdo("click", "4", "key", "a")
        wait("watch", initial)
        xdo("click", "5")
        wait("watch", initial)
        button(313)
        wait("trackpad", initial, "-")
        current = fields()
        for request in ("guest-scroll", "scroll up " + current[15], current[0] + " scroll down " + current[15]):
            desk.stdin.write((request + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError("The request pipe accepted wheel input.")

        # The original opener, toolbar, margin, horizontal axis, modified
        # wheel and held-button gestures must leave both counters untouched.
        button(313)
        move(431, 846)
        xdo("click", "4")
        move(20, 450)
        xdo("click", "5")
        move()
        xdo("click", "6", "click", "7")
        for modifier in ("ctrl", "shift", "alt"):
            xdo("keydown", modifier)
            try:
                xdo("click", "4", "sleep", ".15")
            finally:
                xdo("keyup", modifier)
            # Also exercise quick releases without waiting between events.
            xdo("keydown", "--delay", "0", modifier, "click", "--delay", "0", "5",
                "keyup", "--delay", "0", modifier)
        wait("trackpad", initial, "-")
        xdo("mousedown", "3")
        try:
            button(431)
            button(496)
        finally:
            xdo("mouseup", "3")
        move()
        xdo("mousedown", "1")
        try:
            xdo("click", "4", "click", "5")
        finally:
            xdo("mouseup", "1")
        wait("trackpad", initial, "-")

        buttons_only = os.environ.get("FISSION_TEST_WHEEL") == "buttons"
        turns = 0 if buttons_only else 1
        xdo("click", "4")
        wait("trackpad", (turns, 0, 16 - turns), "-" if buttons_only else "Sent scroll up")
        xdo("click", "5")
        wait("trackpad", (turns, turns, 16), "-" if buttons_only else "Sent scroll down")
        button(431)
        wait("trackpad", (turns + 1, turns, 15), "Sent scroll up")
        button(496)
        wait("trackpad", (turns + 1, turns + 1, 16), "Sent scroll down")

        # No queue across frames. A burst on a single revision sends once.
        move()
        xdo("click", "--repeat", "6", "--delay", "0", "5")
        final = (1, 1, 16) if buttons_only else (2, 3, 17)
        wait("trackpad", final, "Sent scroll down")
        xdo("windowfocus", "0", "windowfocus", screen, "click", "4")
        wait("watch", final)
        button(313)
        wait("trackpad", final, "-")
        if os.environ.get("FISSION_TEST_DRAG") == "1":
            # A long drag needs two movement packets. The fourth packet
            # has to reach the guest or the mouse will still be down.
            button(810)
            wait("drag", final, "-", (0, 0, 0))
            move(900, 450)
            xdo("mousedown", "1")
            try:
                move(100, 450)
            finally:
                xdo("mouseup", "1")
            wait("trackpad", final, "Sent drag", (1, 2, 1))
            print("Verified a four-packet IntelliMouse drag including the release.")
        xdo("key", "Escape", "click", "5")
        wait("watch", final)
        xdo("key", "Escape")
        wait("desk", None)
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, w * 632 // 1000, h * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    if os.environ.get("FISSION_TEST_WHEEL") == "buttons":
        print("Verified scroll buttons and refusal of physical wheel input on the older display.")
    else:
        print("Verified IntelliMouse wheel steps, visible selection, repeats, cancellation and focus loss.")
