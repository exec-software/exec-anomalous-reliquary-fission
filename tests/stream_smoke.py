# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the private stream against a ticking VGA guest on an isolated X server."""

import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import Image, ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from preview_smoke import RGB, bands, key_marker
from startup_smoke import click, wait_panel, xdo


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run this test only through desk-smoke.sh on its private X server.")
    command = [launcher, "--json", "desk", base / "preview.img", "--accel", "tcg", "--stream", "--requests"]
    with graphical(command, base) as (desk, screen):
        start = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        frame = panel.parent / "screen" / "preview.png"
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)

        def fields():
            p = panel.read_text(encoding="ascii").split("|")
            if (len(p) != 17 or p[5:7] != ["running", "none"] or p[10:12] != start[10:12]
                    or p[13] == "unavailable"):
                raise RuntimeError(f"Unexpected guest, state or display during streaming: {p}")
            return p

        def pixels():
            return ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB")

        def visible():
            with Image.open(frame) as image:
                expected = bands(image.convert("RGB"))
            actual = pixels()
            if bands(actual) != expected or expected[:3] != RGB or not expected[3] or expected[3][1] != 255:
                return None
            if key_marker(actual) != (0, 0):
                raise RuntimeError("The read-only viewer sent a key into the guest.")
            return expected[3]

        def deny(action):
            desk.stdin.write((action + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 10)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Expected refusal for {action}.")

        def change(key, view):
            previous = fields()
            xdo("key", key)
            deadline = time.monotonic() + 12
            current = previous
            while desk.poll() is None and time.monotonic() < deadline:
                current = fields()
                if current[0] != previous[0] and current[13] == view:
                    if view == "desk":
                        if current[16] == "ready" and not frame.exists() and bands(pixels())[:3] != RGB:
                            return current
                    elif current[16] == ("stream" if view == "watch" else "ready") and visible() is not None:
                        return current
                time.sleep(0.02)
            raise RuntimeError(f"Expected {view} after {key}, saw {current}.")

        def observe(watch, count):
            # Count only distinct BIOS ticks that reached the window. A frame
            # counter advancing while the displayed pixels stay stale must fail.
            seen = set()
            first = None
            number = int(watch[15])
            deadline = time.monotonic() + 15
            while desk.poll() is None and time.monotonic() < deadline:
                current = fields()
                if current[0] != watch[0] or current[13] != "watch" or current[16] != "stream":
                    raise RuntimeError(f"Stream ended unexpectedly: {current}")
                if int(current[15]) > number:
                    tick = visible()
                    if tick is not None and tick not in seen and fields() == current:
                        seen.add(tick)
                        number = int(current[15])
                        now = time.monotonic()
                        if first is None:
                            first = now
                        if len(seen) == count:
                            return (count - 1) / (now - first)
                time.sleep(0.015)
            raise RuntimeError(f"Expected {count} changing VGA frames, saw {len(seen)}.")

        if fields()[16] != "ready" or frame.exists():
            raise RuntimeError("Streaming began without a local display request.")
        for action in ("stream", "screen", "watch"):
            deny(action)
        if fields() != start or frame.exists():
            raise RuntimeError("The request pipe changed the initial desk.")
        change("v", "preview")
        watch = change("a", "watch")
        for action in ("stream", "freeze", "shown " + watch[15], "tap up " + watch[15], "pause", "shutdown"):
            deny(action)
        rate = observe(watch, 10)
        frozen = change("a", "preview")
        still = visible()
        time.sleep(0.8)
        if fields() != frozen or still is None or visible() != still:
            raise RuntimeError("Freeze failed to retain a stable still and disconnect the stream.")
        observe(change("a", "watch"), 3)
        change("Escape", "desk")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, width * 632 // 1000, height * 770 // 1000)
    print(f"Observed {rate:.1f} distinct VGA ticks/s on Xvfb. Verified Freeze, restart, pipe isolation and shutdown.")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
