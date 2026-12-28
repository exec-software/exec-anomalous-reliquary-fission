# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Compare Fission's actual Xvfb pixels with a private, ticking VGA guest."""

import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import Image, ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from startup_smoke import click, wait_panel, xdo


RGB = ((255, 0, 0), (0, 255, 0), (0, 0, 255))


def bands(image):
    # Check solid 9 x 9 patches at the centers of all four bands.
    x = image.width // 2
    result = []
    for index in (1, 3, 5, 7):
        y = image.height * index // 8
        colors = image.crop((x - 4, y - 4, x + 5, y + 5)).getcolors(1)
        result.append(colors[0][1] if colors else None)
    return tuple(result)


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run this test only through desk-smoke.sh on its private X server.")
    command = [launcher, "--json", "desk", base / "preview.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        frame = panel.parent / "screen" / "preview.png"
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        # The aspect-fit guest is centered in the middle 64.4% of the desk.
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)

        def pixels():
            return bands(ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB"))

        def caption():
            # A paused guest has identical pixels before and after refresh.
            # Wait for the new still number on the actual window as well.
            area = (left + width * 40 // 1000, top + height * 820 // 1000,
                    left + width * 320 // 1000, top + height * 880 // 1000)
            return ImageGrab.grab(bbox=area, xdisplay=display).tobytes()

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def receipt(action, allow=False, state=None):
            desk.stdin.write((action + "\n").encode("ascii"))
            expected = {"event": "denied"}
            if allow:
                wait_panel(desk, base, state, action)
                if select.select([desk.stdout], [], [], 0)[0]:
                    raise RuntimeError(f"Unexpected reply before approving {action}.")
                click(screen, width * 632 // 1000, height * 770 // 1000)
                expected = {"event": "completed", "action": action}
            if not select.select([desk.stdout], [], [], 10)[0] or json.loads(desk.stdout.read(4096)) != expected:
                raise RuntimeError(f"Expected {expected} for {action}.")

        def change_view(state, key):
            before = fields()
            previous = caption()
            if key == "click":
                click(screen, width * 340 // 1000, height * 480 // 1000)
            else:
                xdo("key", key)
            view = "desk" if key == "Escape" else "preview"
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and desk.poll() is None:
                current = fields()
                if int(current[0]) > int(before[0]):
                    if current[5:7] != [state, "none"] or current[13] != view:
                        raise RuntimeError(f"Unexpected panel after {key}: {current}")
                    if view == "desk":
                        if frame.exists():
                            raise RuntimeError("Escape left a private screen on disk.")
                        if pixels()[:3] != RGB:
                            return
                    else:
                        with Image.open(frame) as image:
                            expected = bands(image.convert("RGB"))
                        if expected[:3] != RGB or expected[3] is None or expected[3][1] != 255:
                            raise RuntimeError(f"Unexpected BIOS pattern: {expected}")
                        if pixels() == expected and caption() != previous:
                            return expected
                time.sleep(0.05)
            raise RuntimeError(f"Missing {state} {view} or stale display after {key}.")

        for action in ("screen", "preview", "refresh"):
            receipt(action)
        if frame.exists():
            raise RuntimeError("A pipe request captured the guest.")
        original = change_view("running", "v")
        before = fields()
        xdo("key", "p", "q")
        for action in ("status", "pause", "resume", "shutdown", "screen", "preview", "refresh"):
            receipt(action)
        time.sleep(0.4)
        if fields() != before or pixels() != original:
            raise RuntimeError("Preview changed without a local refresh.")
        if change_view("running", "r") == original:
            raise RuntimeError("Refresh did not show a new BIOS tick.")
        change_view("running", "Escape")
        xdo("key", "p")
        wait_panel(desk, base, "paused")
        paused = change_view("paused", "click")
        receipt("resume")
        time.sleep(0.3)
        if change_view("paused", "r") != paused:
            raise RuntimeError("The BIOS clock advanced while paused.")
        change_view("paused", "Escape")
        receipt("resume", True, "paused")
        wait_panel(desk, base, "running")
        receipt("shutdown", True, "running")


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified local preview pixels, explicit refresh, paused display and request isolation.")
