# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check that advisory COM1 reports leave the private desk and its controls usable."""

import json
import os
from pathlib import Path
import select
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from startup_smoke import click, wait_panel, xdo
from test_session import HALT, READY, serial_image


def exercise(launcher, base, expected, *events):
    image = base / "report.img"
    original = serial_image((base / "original.img").read_bytes(), *events)
    image.write_bytes(original)
    command = [launcher, "--json", "desk", image, "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        def check(fields):
            if any(text in "|".join(fields) for text in (HALT["detail"], HALT["kind"], *names)):
                raise RuntimeError("The desk forwarded guest text into the panel.")
            return fields[16:] == ["-", expected]

        names = [event["event"] for event in events]
        # The controller can be running before the BIOS reaches COM1.
        deadline = time.monotonic() + 20
        while not check(wait_panel(desk, base, "running")):
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Missing guest report {expected} while running.")

        desk.stdin.write(b"status\n")
        if not check(wait_panel(desk, base, "running", "status")):
            raise RuntimeError("Status review lost the guest report.")
        click(screen, 810, 616)
        receipt = dict(event="completed", action="status", state="running")
        if not select.select([desk.stdout], [], [], 15)[0] or json.loads(desk.stdout.read(4096)) != receipt:
            raise RuntimeError("The status receipt must describe only the provider state.")
        wait_panel(desk, base, "running")
        xdo("key", "p")
        if not check(wait_panel(desk, base, "paused")):
            raise RuntimeError("Pausing lost the guest report.")
        xdo("key", "q")
        if not check(wait_panel(desk, base, "paused", "end")):
            raise RuntimeError("Stop review lost the guest report.")
        click(screen, 810, 616)
    if image.read_bytes() != original:
        raise RuntimeError("The report test changed its backing disk.")


if __name__ == "__main__":
    launcher, work = sys.argv[1:]
    base = Path(work)
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run this test only through desk-smoke.sh on its private X server.")
    shell = dict(READY, level="info", detail=HALT["detail"])
    boot = dict(shell, event="boot.ready")
    exercise(launcher, base, "shell", shell, boot)
    exercise(launcher, base, "halted", boot, HALT, shell)
    print("Guest milestones and kernel halts preserved status, pause and stop controls.")
