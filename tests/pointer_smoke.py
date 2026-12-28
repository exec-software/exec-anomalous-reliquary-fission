# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check real PS/2 movement and button edges in the rendered trackpad window."""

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


def status_swatches(window, columns):
    # Both VGA guests draw status swatches at the bottom of a 320x200
    # screen. Account for the aspect fit and the unused border on either axis.
    scale = min(window.width * .914 / 320, window.height * .644 / 200)

    def sample(x):
        px = round(window.width * .5 + scale * (x - 160))
        py = round(window.height * .45 + scale * 92)
        return tuple(c >> 2 for c in window.getpixel((px, py)))

    return tuple(sample(x) for x in columns)


def read_mouse(window):
    a, b, left, right = status_swatches(window, (100, 140, 180, 220))
    axes = (a, b)
    if any(blue != 42 for _, _, blue in axes):
        return None
    x, y = (((r | (g << 6)) + 2048) % 4096 - 2048 for r, g, _ in axes)
    return x, y, left, right


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run only on the private display created by desk-smoke.sh.")
    command = [launcher, "--json", "desk", base / "pointer.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        frame = panel.parent / "screen" / "preview.png"

        def geometry():
            data = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
            left, top, w, h = (int(data[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
            return w, h, (left, top, left + w, top + h)

        width, height, bounds = geometry()
        expected = (160, 100, (0, 0, 32), (0, 0, 32))

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait(view, notice=None):
            # Let two frames pass to catch stray events or repeated clicks.
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + 10
            observed = state = None
            while time.monotonic() < deadline and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Unexpected change during a trackpad gesture: {state}")
                if state[13] == view and (notice is None or state[8] == notice):
                    observed = read_mouse(ImageGrab.grab(bbox=bounds, xdisplay=display).convert("RGB"))
                    if view == "desk" and observed is None and not frame.exists():
                        return
                    if view == "preview" and frame.exists() and observed == expected:
                        return
                    if observed == expected and state[8] != "pending" and int(state[15]) >= target:
                        return
                time.sleep(.04)
            raise RuntimeError(f"Expected {view} {notice} with {expected}, got {observed} on {state}.")

        def point(x, y):
            return (x * width + 999) // 1000, (y * height + 999) // 1000

        def button(x):
            click(screen, *point(x, 846))

        def move(x, y):
            px, py = point(x, y)
            xdo("mousemove", "--window", screen, str(px), str(py))

        def drag(start, end, *, via=None, switch=False, hold=False):
            move(*start)
            xdo("mousedown", "1")
            try:
                if via is not None:
                    move(*via)
                move(*end)
                if hold:
                    wait("trackpad")  # No guest event before release.
                if switch:
                    xdo("windowfocus", "0", "windowfocus", screen)
            finally:
                xdo("mouseup", "1")

        def deny(action):
            desk.stdin.write((action + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Accepted a pointer proposal from the request pipe: {action}")

        xdo("key", "v")
        wait("preview")
        xdo("key", "a")
        wait("watch")
        deny("trackpad")
        drag((400, 450), (500, 370))
        wait("watch")
        button(313)
        wait("trackpad", "-")
        # A second click on the mode selector, even after a new frame,
        # must miss both guest buttons.
        button(313)
        wait("trackpad", "-")
        current = fields()
        for request in ("guest-move", "guest-click", "move 50 -25 " + current[15],
                        current[0] + " click left " + current[15], "pause"):
            deny(request)

        # This screen is a relative pad. Taps, leaving it then returning,
        # and crossing between the buttons must all be inert.
        click(screen, *point(500, 450))
        # A wheel interrupts a pending stroke or click, including when
        # another wheel event arrives before the held button goes up.
        for start, end in (((400, 450), (500, 370)), ((85, 846), (85, 846))):
            move(*start)
            xdo("mousedown", "1")
            try:
                move(*end)
                xdo("click", "4", "click", "5")
            finally:
                xdo("mouseup", "1")
        drag((400, 450), (500, 370), via=(25, 450))
        drag((85, 846), (181, 846))
        drag((85, 846), (85, 846), via=(500, 450))
        xdo("key", "p", "q", "k", "a", "Return")
        wait("trackpad", "-")

        # At 1280x800, a 128 by -64 pixel stroke means +50, -25 counts.
        if (width, height) != (1280, 800):
            raise RuntimeError(f"Unexpected private display size: {width}x{height}.")
        drag((400, 450), (500, 370), hold=True)
        expected = (210, 75, (0, 0, 32), (0, 0, 32))
        wait("trackpad", "Sent movement")
        button(85)
        expected = (210, 75, (1, 1, 32), (0, 0, 32))
        wait("trackpad", "Sent left click")
        button(181)
        expected = (210, 75, (1, 1, 32), (1, 1, 32))
        wait("trackpad", "Sent right click")
        drag((500, 370), (400, 450))
        expected = (160, 100, (1, 1, 32), (1, 1, 32))
        wait("trackpad", "Sent movement")

        # A resize must cancel a held gesture. The next stroke uses the
        # new physical aspect ratio. A fast burst still makes just one move.
        move(400, 450)
        xdo("mousedown", "1")
        try:
            move(500, 370)
            xdo("windowsize", "--sync", screen, "800", "800")
            width, height, bounds = geometry()
            wait("trackpad", "Sent movement")
            move(500, 370)
        finally:
            xdo("mouseup", "1")
        wait("trackpad", "Sent movement")
        move(400, 450)
        xdo("mousedown", "1")
        try:
            burst = []
            for i in range(1, 81):
                burst.extend(("mousemove", "--window", screen, str(320 + i), str(360 - i)))
            xdo(*burst)
        finally:
            xdo("mouseup", "1")
        expected = (210, 50, (1, 1, 32), (1, 1, 32))
        wait("trackpad", "Sent movement")

        drag((400, 450), (500, 370), switch=True)
        wait("watch")
        button(313)
        wait("trackpad", "-")
        drag((85, 846), (85, 846), switch=True)
        wait("watch")
        button(313)
        wait("trackpad", "-")
        xdo("key", "Escape")
        wait("watch")
        button(313)
        wait("trackpad", "-")
        button(639)
        wait("watch")
        xdo("key", "Escape")
        wait("desk")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, *point(632, 770))


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified relative PS/2 motion, button edges, cancellation, focus and request isolation.")
