# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Read guest PS/2 packets before local button-up and after each interruption."""

import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drag_pointer_smoke import read_drag
from history_smoke import graphical
from live_pointer_smoke import held
from startup_smoke import click, wait_panel, xdo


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
        presses = packets = 0

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait(view, notice=None, *, down=False, timeout=12):
            # A press must precede every dragged packet. There must never be
            # an ordinary movement packet, a right edge or a second left press.
            edges = (presses, presses - int(down), 32 + int(down))
            expected = (*position, edges, (0, 0, 32), (0, packets, 42)) if view != "desk" else None
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + timeout
            actual = state = None
            while time.monotonic() < deadline and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Guest changed during live drag: {state}")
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
            xdo("mousemove", "--window", screen, str(x), str(y))

        def arm():
            button(810)
            wait("drag", "-")
            button(705)
            wait("pull", "-")

        def deny(request):
            desk.stdin.write((request + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Accepted a live drag request: {request}")

        xdo("key", "v")
        wait("preview")
        xdo("key", "a")
        wait("watch")
        button(313)
        wait("trackpad", "-")
        arm()
        current = fields()
        carry = f"carry 25 -25 {current[15]} {current[15]}"
        for request in ("pull", "guest-live-drag", carry, current[0] + " " + carry, "release", "pause"):
            deny(request)

        # Hovering, tapping and moving within the same rounded position
        # must leave both buttons up, including while the local button is down.
        move(512, 360)
        xdo("click", "1")
        with held():
            move(513, 360)
            wait("pull", "-")
        wait("pull", "-")

        # Each 128-pixel step is 25 guest counts on either axis. Reverse all
        # the way back to the origin without releasing or repeating a packet.
        move(512, 360)
        with held():
            presses += 1
            for x, y, position in ((640, 232, (185, 75)), (768, 360, (210, 100)), (512, 360, (160, 100))):
                move(x, y)
                packets += 1
                wait("pull", "Dragging", down=True)
            deny("release")
            deny(fields()[0] + " release")
            wait("pull", "Dragging", down=True)
        wait("trackpad", "Sent drag")

        # The 15-second limit starts at the first movement. Neither a later
        # movement nor continuing frame updates may extend it. Allow three
        # seconds for scheduling and for the guest's release to reach the screen.
        arm()
        move(512, 360)
        with held():
            started = time.monotonic()
            move(640, 360)
            position = (185, 100)
            presses += 1
            packets += 1
            wait("pull", "Dragging", down=True)
            time.sleep(5)
            move(512, 360)
            position = (160, 100)
            packets += 1
            wait("pull", "Dragging", down=True)
            wait("trackpad", "Drag ended", timeout=started + 18 - time.monotonic())
            elapsed = time.monotonic() - started
            if elapsed < 15:
                raise RuntimeError(f"Live drag ended too early after {elapsed:.2f}s.")
            move(640, 360)
        wait("trackpad", "Drag ended")

        # Each interruption must release the *guest* before local button-up.
        # Returning inside the pad must not resume the interrupted stroke.
        for interrupt in ("edge", "3", "4", "resize", "focus", "Escape"):
            arm()
            move(512, 360)
            with held():
                direction = 1 if presses % 2 else -1
                move(512 + 128 * direction, 360)
                position = (position[0] + 25 * direction, 100)
                presses += 1
                packets += 1
                wait("pull", "Dragging", down=True)
                if interrupt == "edge":
                    move(32, 360)
                elif interrupt == "resize":
                    xdo("windowsize", "--sync", screen, "800", "800")
                    xdo("windowsize", "--sync", screen, str(w), str(h))
                elif interrupt == "focus":
                    xdo("windowfocus", "0", "windowfocus", screen)
                elif interrupt == "Escape":
                    xdo("key", "Escape")
                else:
                    xdo("click", interrupt)
                result = ("watch", None) if interrupt in ("focus", "Escape") else ("trackpad", "Sent drag")
                wait(*result)
                move(512, 360)
            wait(*result)
            if interrupt == "focus":
                button(313)
                wait("trackpad", "-")

        xdo("key", "Escape")
        wait("desk")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, w * 632 // 1000, h * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified held PS/2 drag, reversal, release, 15-second limit, six interruptions, taps and pipe denials.")
