# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Read the guest's PS/2 position during a held motion on a private X server."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from pointer_smoke import read_mouse
from startup_smoke import click, wait_panel, xdo


@contextmanager
def held(button="1"):
    xdo("mousedown", button)
    try:
        yield
    finally:
        xdo("mouseup", button)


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
        position = (160, 100)

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait(view, notice=None):
            # Every sample includes both press and release counts and held bits.
            expected = (*position, (0, 0, 32), (0, 0, 32)) if view != "desk" else None
            # Wait by frame number so the same check covers idle and moving updates.
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + 12
            state = actual = None
            while time.monotonic() < deadline and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Guest changed during live movement: {state}")
                if (state[13] == view and state[8] != "pending" and (notice is None or state[8] == notice)
                        and (view in ("preview", "desk") or int(state[15]) >= target)):
                    actual = read_mouse(ImageGrab.grab(bbox=bounds, xdisplay=display).convert("RGB"))
                    if actual == expected:
                        return
                time.sleep(.04)
            raise RuntimeError(f"Expected {view} {notice} with {expected}, got {actual} on {state}.")

        def button(x):
            click(screen, w * x // 1000, h * 846 // 1000)

        def move(x, y):
            xdo("mousemove", "--window", screen, str(w * x // 1000), str(h * y // 1000))

        def enter():
            button(313)
            wait("trackpad", "-")
            button(725)
            wait("live", "-")

        xdo("key", "v")
        wait("preview")
        xdo("key", "a")
        wait("watch")
        enter()
        current = fields()
        for request in ("live", "guest-move", "slide 4 1 2 3", "move 50 -25 " + current[15],
                        current[0] + " move 50 -25 " + current[15], "pause"):
            desk.stdin.write((request + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Accepted a live pointer request: {request}")

        # Double activation, the old click controls, hovering and taps stay local.
        for x in (725, 85, 181):
            button(x)
        move(400, 450)
        xdo("click", "1", "click", "3", "click", "4", "click", "5")
        with held("3"):
            move(500, 370)
            with held():
                move(600, 450)
        wait("live", "-")

        # Leaving the pad, a second button or a wheel turn cancels the stroke.
        for interrupt in ("edge", "3", "4"):
            move(400, 450)
            with held():
                if interrupt == "edge":
                    move(25, 450)
                    wait("live", "-")
                else:
                    xdo("click", interrupt)
                move(500, 370)
                wait("live", "-")
        wait("live", "-")

        # Confirm each position in the guest while the same press is held.
        # At 1280x800, 128 horizontal and 64 vertical pixels give 50 and 25 counts.
        move(400, 450)
        with held():
            move(500, 370)
            position = (210, 75)
            wait("live", "Sent movement")
            move(550, 530)
            position = (235, 125)
            wait("live", "Sent movement")
            move(450, 450)
            position = (185, 100)
            wait("live", "Sent movement")
        wait("live", "Sent movement")  # Release must not repeat the stroke.
        # A stream of single-pixel changes must not lose the fractional
        # remainder at every frame. Verify the final total in both directions.
        move(400, 450)
        with held():
            for sign in (1, -1):
                start = 512 if sign == 1 else 640
                burst = []
                for offset in range(1, 129):
                    burst.extend(("mousemove", "--window", screen, str(start + sign * offset),
                                  "360", "sleep", ".006"))
                xdo(*burst)
                position = (185 + (50 if sign == 1 else 0), 100)
                wait("live", "Sent movement")
        wait("live", "Sent movement")
        button(313)
        wait("trackpad", "-")
        # Returning to the ordinary trackpad restores movement on release.
        move(450, 450)
        with held():
            move(400, 450)
            wait("trackpad", "-")
        position = (160, 100)
        wait("trackpad", "Sent movement")
        button(725)
        wait("live", "-")

        for cancel in (("windowfocus", "0", "windowfocus", screen), ("key", "Escape")):
            move(400, 450)
            with held():
                xdo(*cancel)
                move(500, 370)
            wait("watch")
            enter()
        button(606)
        wait("watch")
        xdo("key", "Escape")
        wait("desk")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, w * 632 // 1000, h * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified three live positions before release, zero guest clicks, cancellation and request isolation.")
