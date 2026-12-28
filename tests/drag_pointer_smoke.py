# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the sequence of actual PS/2 packets behind a one-shot guest drag."""

import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from live_pointer_smoke import held
from pointer_smoke import read_mouse, status_swatches
from startup_smoke import click, wait_panel, xdo


def read_drag(window):
    mouse = read_mouse(window)
    if mouse is not None:
        # Only a movement packet between left-down and left-up advances
        # the second counter. A delta bundled with the press advances the first.
        return (*mouse, status_swatches(window, (260,))[0])


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run only on the private display created by desk-smoke.sh.")
    command = [launcher, "--json", "desk", base / "pointer.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        data = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, w, h = (int(data[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        if (w, h) != (1280, 800):
            raise RuntimeError(f"Unexpected private display size: {w}x{h}.")
        bounds = (left, top, left + w, top + h)
        expected = (160, 100, (0, 0, 32), (0, 0, 32), (0, 0, 42))

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait(view, notice=None):
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + 12
            actual = state = None
            while time.monotonic() < deadline and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Guest changed during drag: {state}")
                if (state[13] == view and state[8] != "pending" and (notice is None or state[8] == notice)
                        and (view in ("preview", "desk") or int(state[15]) >= target)):
                    actual = read_drag(ImageGrab.grab(bbox=bounds, xdisplay=display).convert("RGB"))
                    if actual == expected:
                        return
                time.sleep(.04)
            raise RuntimeError(f"Expected {view} {notice} with {expected}, got {actual} on {state}.")

        def button(x):
            click(screen, w * x // 1000, h * 846 // 1000)

        def move(x, y):
            xdo("mousemove", "--window", screen, str(w * x // 1000), str(h * y // 1000))

        def arm():
            button(810)
            wait("drag", "-")

        xdo("key", "v")
        wait("preview")
        xdo("key", "a")
        wait("watch")
        button(313)
        wait("trackpad", "-")
        arm()
        revision, frame = fields()[0], fields()[15]
        for request in ("drag", "guest-drag", "drop 50 -25 " + frame,
                        revision + " drop 50 -25 " + frame, "pause"):
            desk.stdin.write((request + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Accepted a guest drag request: {request}")

        # Taps and a second click on the selector must never reach the guest.
        button(810)
        move(400, 450)
        xdo("click", "1")
        for interrupt in ("edge", "3", "4", "resize"):
            move(400, 450)
            with held():
                move(500, 370)
                if interrupt == "edge":
                    move(25, 450)
                elif interrupt == "resize":
                    xdo("windowsize", "--sync", screen, "800", "800")
                    xdo("windowsize", "--sync", screen, str(w), str(h))
                else:
                    xdo("click", interrupt)
                move(600, 290)
            wait("drag", "-")
        button(313)
        wait("trackpad", "-")

        for cancel in (("windowfocus", "0", "windowfocus", screen), ("key", "Escape")):
            arm()
            move(400, 450)
            with held():
                move(600, 290)
                xdo(*cancel)
            wait("watch")
            button(313)
            wait("trackpad", "-")

        # A held stroke across two frames is local. Releasing at +256,-128
        # host pixels commits one quarter-scale drag with both buttons up.
        arm()
        move(400, 450)
        with held():
            move(600, 290)
            wait("drag", "-")
        expected = (210, 75, (1, 1, 32), (0, 0, 32), (0, 1, 42))
        wait("trackpad", "Sent drag")

        # An ordinary stroke now moves at half scale, with no new button edges.
        move(500, 370)
        with held():
            move(400, 450)
        expected = (160, 100, (1, 1, 32), (0, 0, 32), (1, 1, 42))
        wait("trackpad", "Sent movement")

        # Vary the start time around the next scheduled image replacement.
        # Redrawing the previous image on press used to lose quick strokes.
        # Each release must work on the first attempt, without a retry.
        for index, delay in enumerate((.19, .22, .25, .28, .31, .29, .26, .23)):
            time.sleep(delay)
            move(400, 450)
            with held():
                move(300 if index % 2 else 500, 450)
            expected = (160 if index % 2 else 210, 100, (1, 1, 32), (0, 0, 32), (index + 2, 1, 42))
            wait("trackpad", "Sent movement")

        # A longer stroke needs two PS/2 packets. Both must precede release.
        arm()
        move(900, 450)
        with held():
            move(100, 450)
        expected = (-40, 100, (2, 2, 32), (0, 0, 32), (9, 3, 42))
        wait("trackpad", "Sent drag")
        arm()
        button(606)
        wait("watch")
        xdo("key", "Escape")
        expected = None
        wait("desk")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, w * 632 // 1000, h * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified PS/2 drag order, release, cancellation, return to ordinary motion and request isolation.")
