# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check approved pipe proposals against the BIOS key log on private Xvfb."""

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
from startup_smoke import click, wait_panel, xdo
from typing_smoke import keystrokes


KEYS = (("key-up", 0x4800), ("key-down", 0x5000), ("key-left", 0x4B00),
        ("key-right", 0x4D00), ("key-esc", 27), ("key-enter", 13))


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run this test only through desk-smoke.sh on its private X server.")
    record = base / "agent-key-history"
    command = [launcher, "--json", "desk", base / "typing.img", "--accel", "tcg", "--requests",
               "--record", record]
    with graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")[10:12]
        panel, = base.glob("fission-ny-*/panel")
        frame = panel.parent / "screen" / "preview.png"
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)

        def request(action, *, approve=None):
            desk.stdin.write((action + "\n").encode("ascii"))
            if approve is not None:
                review = wait_panel(desk, base, "running", action)
                if review[10:12] != guest or review[13] != "desk" or frame.exists():
                    raise RuntimeError(f"Unexpected guest or screen access during review of {action}.")
                xdo("key", "Return")
                if select.select([desk.stdout], [], [], 0.2)[0]:
                    raise RuntimeError(f"Unexpected reply before the operator clicked for {action}.")
                click(screen, width * (632 if approve else 852) // 1000, height * 770 // 1000)
            expected = {"event": "completed", "action": action} if approve else {"event": "denied"}
            if (not select.select([desk.stdout], [], [], 15)[0]
                    or json.loads(desk.stdout.read(4096)) != expected):
                raise RuntimeError(f"Expected {expected} for {action}.")

        def view(key, name, expected=None):
            # The operator opens the viewer separately. Only pixels painted
            # by the BIOS on the actual window count as evidence of a tap.
            xdo("key", key)
            deadline = time.monotonic() + 12
            refresh = time.monotonic() + 1
            seen = None
            while time.monotonic() < deadline and desk.poll() is None:
                fields = panel.read_text(encoding="ascii").split("|")
                if fields[5:7] != ["running", "none"] or fields[10:12] != guest:
                    raise RuntimeError(f"Guest or review changed during observation: {fields}")
                if fields[13] == name:
                    seen = keystrokes(ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB"))
                    if seen == expected and (name != "desk" or not frame.exists()):
                        return
                    # The first still can precede the BIOS ready stripe.
                    # Refresh only the picture. Never resend guest input.
                    if name == "preview" and time.monotonic() >= refresh:
                        xdo("key", "r")
                        refresh = time.monotonic() + 1
                time.sleep(0.05)
            raise RuntimeError(f"Expected {name} with BIOS keys {expected}, saw {seen}.")

        def inspect(expected):
            wait_panel(desk, base, "running")
            view("v", "preview", expected)
            request("key-enter")  # The private viewer must reject the pipe.
            view("Escape", "desk")

        inspect([])
        for malformed in ("key-a", "key-up key-enter", "paste", "screen"):
            request(malformed)
        request("key-enter", approve=False)
        inspect([])
        for action, _ in KEYS:
            request(action, approve=True)
        inspect([code for _, code in KEYS])
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, width * 632 // 1000, height * 770 // 1000)

    history = json.loads(subprocess.check_output([launcher, "--json", "history", record], timeout=15))
    rows = history["entries"]
    expected = [("key-enter", "denied", "none")] + [(action, "allowed", "completed") for action, _ in KEYS]
    if [(row["action"], row["decision"], row["outcome"]) for row in rows] != expected:
        raise RuntimeError("The history disagrees with the reviewed navigation keys.")
    tags = {row["tag"] for row in rows[1:]}
    if rows[0]["tag"] is not None or None in tags or len(tags) != len(KEYS):
        raise RuntimeError("Expected a separate Dimension receipt only for each approved key.")


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified one denial, six one-use navigation approvals and the guest's visible BIOS key log.")
