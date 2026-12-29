# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Compare host key symbols and physical positions in a US BIOS guest."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from live_pointer_smoke import held
from startup_smoke import click, wait_panel, xdo
from typing_smoke import keystrokes


@contextmanager
def layout(display, name):
    # Change only this Xvfb's keymap. Restore even on a failed assertion.
    original = subprocess.check_output(["xkbcomp", "-xkb", display, "-"], timeout=5)
    rules = subprocess.check_output(["setxkbmap", "-model", "pc105", "-layout", name,
                                     "-option", "", "-print"], timeout=5)
    load = ["xkbcomp", "-w", "0", "-", display]
    try:
        subprocess.run(load, input=rules, check=True, timeout=5)
        yield
    finally:
        subprocess.run(load, input=original, check=True, timeout=5)


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")
    command = [launcher, "--json", "desk", base / "typing.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)
        expected = []

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait(view, *, stopped=False):
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + 10
            actual = state = None
            while time.monotonic() < deadline and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Unexpected guest state while typing: {state}")
                if not stopped and state[13] == view and state[8] == "typing-stopped":
                    raise RuntimeError(f"Unexpected refusal in {view}.")
                if (state[13] == view and (view == "preview" or int(state[15]) >= target)
                        and (view not in ("typing", "physical") or state[8] == "-")
                        and (not stopped or state[8] == "typing-stopped")):
                    image = ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB")
                    actual = keystrokes(image)
                    if actual == expected:
                        return image
                time.sleep(.04)
            raise RuntimeError(f"Expected {view} and BIOS keys {expected}, saw {actual} on {state}.")

        def choose(x, view):
            click(screen, width * x // 1000, height * 846 // 1000)
            wait(view)

        def deny(action):
            desk.stdin.write((action + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Expected refusal for {action}.")

        xdo("key", "v")
        wait("preview")
        xdo("key", "a")
        wait("watch")
        with layout(display, "de"):
            # A letter arriving between the down and up of a layout click
            # must not be interpreted in either mode, even before Enter.
            choose(139, "typing")
            xdo("mousemove", "--window", screen, str(width * 430 // 1000), str(height * 846 // 1000))
            with held():
                xdo("key", "y", "Return")
                wait("watch", stopped=True)
            choose(139, "typing")
            xdo("key", "y", "z")
            expected.extend(b"yz")
            wait("typing")
            deny("physical " + fields()[15])
            choose(430, "physical")
            state = fields()
            position = f"position 1 {state[15]} 29 0"
            for action in ("physical", "guest-type", "guest-position", position, state[0] + " " + position, "pause"):
                deny(action)
            # Both strokes start on a German keyboard. The US BIOS now sees
            # the positions of Z, Y, semicolon, shifted apostrophe and ISO.
            xdo("key", "--delay", "45", "y", "z", "odiaeresis", "shift+adiaeresis", "less", "shift+less")
            expected.extend(b'zy;"\\|')
            image = wait("physical")
            # On this BIOS the ISO key produces the same characters as
            # backslash. Recover the scan byte to distinguish the two.
            for row in (len(expected) - 1, len(expected)):
                _, green, blue = image.getpixel((image.width // 2, image.height * (2 * row + 1) // 80))
                if ((green >> 4) | ((blue & 60) << 2)) != 0x56:
                    raise RuntimeError("The extra ISO key did not reach the guest as scan 0x56.")
            xdo("key", "ctrl+v", "alt+n", "super+b")
            xdo("keydown", "z")
            try:
                time.sleep(1.1)
            finally:
                xdo("keyup", "z")
            expected.extend(b"y")
            wait("physical")
            xdo("key", "Escape", "m", "Return")
            wait("watch")

        with layout(display, "fr"):
            # A new typing session must start back in ordinary symbol mode.
            choose(139, "typing")
            xdo("key", "a", "z")
            expected.extend(b"az")
            wait("typing")
            choose(430, "physical")
            xdo("key", "--delay", "45", "a", "z", "q", "w", "ampersand", "eacute", "shift+a", "Return")
            expected.extend(b"qwaz12Q\r")
            wait("physical")
            xdo("windowfocus", "0", "windowfocus", screen, "key", "b")
            wait("watch")
            choose(139, "typing")
            choose(430, "physical")
            xdo("key", "F2", "Return", "v", "p", "q")
            wait("watch", stopped=True)

        xdo("key", "Escape")
        wait_panel(desk, base, "running")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, width * 632 // 1000, height * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified German and French key positions, ISO, Shift, repeat filtering, focus and pipe isolation.")
