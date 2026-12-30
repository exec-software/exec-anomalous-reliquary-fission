# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Drive X11 composition and check the actual BIOS bytes in a disposable guest."""

import json
import os
from pathlib import Path
import select
import sys
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from physical_keys_smoke import layout
from startup_smoke import click, wait_panel, xdo
from typing_smoke import keystrokes


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")

    # Exercise real commits for both a multi-character string and an
    # unsupported scalar, independent of the desktop's input method.
    compose = base / "compose.XCompose"
    compose.write_text('include "%L"\n<dead_acute> <x> : "xy"\n<dead_acute> <w> : "Ω" U03A9\n',
                       encoding="utf-8")
    os.environ.update(XCOMPOSEFILE=str(compose), XMODIFIERS="@im=none", SDL_IM_MODULE="none",
                      LC_ALL="C.UTF-8", DBUS_SESSION_BUS_ADDRESS="disabled:")
    command = [launcher, "--json", "desk", base / "compose.img", "--accel", "tcg", "--requests"]
    streaming = os.environ.get("FISSION_TEST_COMPOSE") == "stream"
    if streaming:
        command.append("--stream")
    with layout(display, "us(intl)"), graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)
        toolbar = (left + width * 321 // 1000, top + height * 808 // 1000,
                   left + width * 513 // 1000, top + height * 884 // 1000)
        original = ImageGrab.grab(bbox=toolbar, xdisplay=display).tobytes()
        expected = []

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def wait(view, strokes=b"", *, stopped=False):
            expected.extend(strokes)
            target = int(fields()[15]) + 2
            deadline = time.monotonic() + 10
            actual = state = None
            while time.monotonic() < deadline and desk.poll() is None:
                state = fields()
                if state[5:7] != ["running", "none"] or state[10:12] != guest[10:12]:
                    raise RuntimeError(f"Guest changed while typing: {state}")
                if (state[13] == view and (view == "preview" or int(state[15]) >= target)
                        and state[8] == ("typing-stopped" if stopped else "-")):
                    # The first still can capture firmware. Wait for the
                    # viewer's button to appear, then check live BIOS pixels.
                    if view == "preview":
                        if ImageGrab.grab(bbox=toolbar, xdisplay=display).tobytes() != original:
                            return
                    elif not streaming or state[16:] == ["stream"]:
                        actual = keystrokes(ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB"))
                        if actual == expected:
                            return
                time.sleep(.04)
            raise RuntimeError(f"Expected {view} and BIOS bytes {expected}, saw {actual} on {state}.")

        def choose(x, view):
            click(screen, width * x // 1000, height * 846 // 1000)
            wait(view)

        def arm():
            choose(139, "typing")
            choose(275, "compose")

        def deny(line):
            desk.stdin.write((line + "\n").encode("ascii"))
            if (not select.select([desk.stdout], [], [], 5)[0]
                    or json.loads(desk.stdout.read(4096)) != {"event": "denied"}):
                raise RuntimeError(f"Expected refusal for {line}.")

        xdo("key", "v")
        wait("preview")
        xdo("key", "a")
        wait("watch")
        choose(139, "typing")
        deny("compose " + fields()[15])
        choose(275, "compose")
        state = fields()
        glyph = f"glyph 1 {state[15]} 233"
        for line in (glyph, state[0] + " " + glyph, "plain " + state[15], "guest-type", "pause"):
            deny(line)

        # The dead key alone emits nothing. Each composed letter must
        # produce exactly one US International sequence inside the BIOS.
        xdo("key", "dead_acute")
        wait("compose")
        xdo("key", "--delay", "85", "e", "dead_tilde", "n", "dead_diaeresis", "u",
            "dead_circumflex", "e", "dead_grave", "a")
        wait("compose", b"'e~n\"u^e\x60a")
        xdo("key", "--delay", "85", "dead_acute", "shift+e", "dead_tilde", "shift+n",
            "dead_diaeresis", "shift+u")
        wait("compose", b"'E~N\"U")
        xdo("key", "--delay", "85", "dead_acute", "space", "dead_diaeresis", "space",
            "dead_circumflex", "space")
        wait("compose", b"' \" ^ ")

        # SDL can emit text even for Alt and Super shortcuts.
        xdo("key", "ctrl+x", "alt+x", "super+x", "Return", "BackSpace", "Tab")
        xdo("keydown", "z")
        try:
            time.sleep(1.1)  # Pass the X11 repeat delay.
        finally:
            xdo("keyup", "z")
        wait("compose", b"z")
        choose(430, "typing")
        xdo("key", "b")
        wait("typing", b"b")
        choose(275, "compose")
        # X11 can keep a pending dead key across mouse clicks. A fresh
        # session must not combine it with the first new letter.
        xdo("key", "dead_acute")
        wait("compose")
        choose(430, "typing")
        choose(275, "compose")
        xdo("key", "e")
        wait("compose", b"e")
        xdo("key", "dead_acute")
        xdo("windowfocus", "0")
        wait("watch")
        xdo("windowfocus", "--sync", screen)
        wait("watch")
        arm()
        xdo("key", "e")
        wait("compose", b"e")
        xdo("key", "Escape", "m", "Return")
        wait("watch")

        for suffix in ("x", "w"):
            arm()
            xdo("key", "--delay", "65", "dead_acute", suffix, "Return", "p", "q")
            wait("watch", stopped=True)

        xdo("key", "Escape")
        wait_panel(desk, base, "running")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, width * 632 // 1000, height * 770 // 1000)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified composed accents, punctuation, shortcut filtering, focus, refusal and pipe isolation.")
