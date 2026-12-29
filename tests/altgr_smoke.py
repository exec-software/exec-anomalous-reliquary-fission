# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Read paired PS/2 right Alt and Shift bytes through Fission's private viewer."""

from contextlib import contextmanager
from ctypes import CDLL, c_void_p
import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from live_pointer_smoke import held as hold_button
from physical_keys_smoke import layout
from startup_smoke import click, wait_panel, xdo
from typing_smoke import keystrokes


@contextmanager
def keyboard(display):
    # Use explicit pc105 X11 positions. A symbolic Alt_R can be remapped
    # away from the physical right Alt key by the German layout.
    x11 = CDLL("libX11.so.6")
    xtest = CDLL("libXtst.so.6")
    x11.XOpenDisplay.restype = c_void_p
    connection = c_void_p(x11.XOpenDisplay(display.encode()))
    if not connection:
        raise RuntimeError("Could not open the private X server.")

    @contextmanager
    def held(*keys):
        pressed = []
        try:
            for key in keys:
                # SDL's X11 repeat filter can combine a release and the
                # next press in the same millisecond. Give each distinct
                # stroke its own server timestamp, including denied chords.
                delay_ms = 10 if not pressed else 0
                if not xtest.XTestFakeKeyEvent(connection, key, 1, delay_ms):
                    raise RuntimeError(f"XTest refused key {key}.")
                pressed.append(key)
            x11.XSync(connection, 0)
            yield
        finally:
            for key in reversed(pressed):
                xtest.XTestFakeKeyEvent(connection, key, 0, 0)
            x11.XSync(connection, 0)

    try:
        yield held
    finally:
        x11.XCloseDisplay(connection)


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")
    command = [launcher, "--json", "desk", base / "altgr.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen), layout(display, "de"), keyboard(display) as held:
        guest = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)
        expected = []

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait(view, scans="", *, stopped=False):
            expected.extend(bytes.fromhex(scans))
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + 10
            actual = state = None
            while time.monotonic() < deadline and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Guest changed while typing: {state}")
                if (state[13] == view and (view == "preview" or int(state[15]) >= target)
                        and state[8] == ("typing-stopped" if stopped else "-")):
                    actual = keystrokes(ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB"))
                    if actual == expected:
                        return
                time.sleep(.04)
            raise RuntimeError(f"Expected {view} and PS/2 bytes {expected}, saw {actual} on {state}.")

        def choose(x, view):
            click(screen, width * x // 1000, height * 846 // 1000)
            wait(view)

        def deny(line):
            desk.stdin.write((line + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Expected refusal for {line}.")

        def tap(*keys):
            with held(*keys):
                pass

        q, e, shift, ctrl, left_alt, right_alt, meta = 24, 26, 50, 37, 64, 108, 133
        xdo("key", "v")
        wait("preview")
        xdo("key", "a")
        wait("watch")
        choose(139, "typing")
        tap(right_alt, q)
        wait("typing")
        choose(430, "physical")
        tap(right_alt, q)
        wait("physical")
        deny("altgr " + fields()[15])
        # An already-held modifier cannot cross the mode boundary.
        with held(right_alt):
            choose(275, "altgr")
            tap(q)
            wait("altgr")
        wait("altgr")  # Drain the pre-held key's release before the new press.
        state = fields()
        level = f"level3 1 {state[15]} 20 0"
        for line in (level, state[0] + " " + level, "plain " + state[15], "guest-type", "pause"):
            deny(line)

        # The guest sees one complete chord per key, even while the local
        # modifier stays down. Never forward a bare make or break.
        with held(right_alt):
            wait("altgr")
            tap(q)
            wait("altgr", "e0 38 10 90 e0 b8")
            tap(shift, e)
            wait("altgr", "e0 38 2a 12 92 aa e0 b8")
        tap(q)
        wait("altgr", "10 90")

        # Left Alt, Ctrl+Alt, GUI and non-printing AltGr chords stay local.
        for keys in ((left_alt, q), (ctrl, left_alt, q), (ctrl, right_alt, q), (meta, right_alt, q),
                     (right_alt, 65), (right_alt, 36), (right_alt, 23), (right_alt, 67)):
            tap(*keys)
        wait("altgr")
        with held(right_alt, q):
            time.sleep(1.1)  # Pass X11's repeat delay.
        wait("altgr", "e0 38 10 90 e0 b8")
        choose(275, "physical")
        tap(right_alt, q)
        tap(e)
        wait("physical", "12 92")

        choose(275, "altgr")
        with held(right_alt):
            xdo("windowfocus", "0", "windowfocus", screen)
            wait("watch")
        choose(139, "typing")
        choose(430, "physical")
        tap(right_alt, q)
        wait("physical")
        choose(275, "altgr")
        tap(right_alt, e)
        wait("altgr", "e0 38 12 92 e0 b8")

        # A new right Alt down during a switch is ambiguous. A trailing
        # Enter must not submit the rest of the line in either mode.
        xdo("mousemove", "--window", screen, str(width * 275 // 1000), str(height * 846 // 1000))
        with hold_button():
            tap(right_alt, q)
            tap(36)
            wait("watch", stopped=True)
        choose(139, "typing")
        xdo("key", "Escape")
        wait("watch")
        xdo("key", "Escape")
        wait_panel(desk, base, "running")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, width * 632 // 1000, height * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified AltGr scan bytes, Shift, paired releases, opt-in, focus, repeats and pipe isolation.")
