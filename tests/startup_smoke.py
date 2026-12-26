# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Click through pre-boot settings on the test's private X server."""

import os
from pathlib import Path
import subprocess
import sys
import time


def xdo(*args):
    return subprocess.check_output(["xdotool", *args], text=True, timeout=5,
                                   stderr=subprocess.DEVNULL).strip()


def window(process):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline and process.poll() is None:
        try:
            result = xdo("search", "--onlyvisible", "--name", "^Fission$")
            time.sleep(0.35)
            # The first SDL frame may replace the initial X11 window.
            if xdo("search", "--onlyvisible", "--name", "^Fission$") != result:
                continue
            xdo("windowfocus", result)
            return result
        except subprocess.CalledProcessError:
            time.sleep(0.1)
    raise RuntimeError("Setup window did not appear.")


def wait_panel(process, base, state, review="none"):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and process.poll() is None:
        for panel in base.glob("fission-ny-*/panel"):
            fields = panel.read_text(encoding="ascii").split("|")
            if fields[5:7] == [state, review]:
                time.sleep(0.5)
                return fields
        time.sleep(0.05)
    raise RuntimeError(f"Missing guest state {state} / {review}")


def click(window, x, y):
    xdo("mousemove", "--window", window, str(x), str(y), "sleep", "0.08", "click", "1")


def before_boot(process, base):
    # Verify the setup display is the only direct child. In particular
    # there must be no QEMU, even a paused one, and no admission worker.
    children = Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()
    names = [Path(f"/proc/{pid}/exe").resolve().name for pid in children]
    if names not in (["desk.native"], ["desk"]) or list(base.glob("fission-ny-*/panel")):
        raise RuntimeError(f"Unexpected pre-boot processes or guest panel: {names}")


def exercise(launcher, image, base, cancel):
    process = subprocess.Popen([launcher, "open", image], env=dict(os.environ, TMPDIR=str(base)),
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    try:
        screen = window(process)
        snapshot, = base.glob("fission-ny-*/setup")
        profile, memory, cores, engine, *_ = snapshot.read_text(encoding="ascii").split("|")
        xdo("key", "Return")
        time.sleep(0.2)
        before_boot(process, base)
        if cancel:
            xdo("key", "Escape")
        else:
            click(screen, 1194, 280)  # Double memory.
            click(screen, 1194, 360)  # Add a CPU.
            if engine == "kvm":
                click(screen, 1194, 462)  # Explicitly use software emulation.
            click(screen, 1194, 543)  # Hide the separate guest console.
            xdo("key", "t")
            before_boot(process, base)
            click(screen, 810, 652)
            panel = wait_panel(process, base, "running")
            expected = [profile, str(2 * int(memory)), str(1 + int(cores)), "tcg"]
            if panel[1:5] != expected:
                raise RuntimeError(f"Expected {expected}, saw {panel[1:5]}")
            live = window(process)
            xdo("key", "p")
            wait_panel(process, base, "paused")
            xdo("key", "q")
            wait_panel(process, base, "paused", "end")
            click(live, 810, 616)
        if process.wait(timeout=10) or process.stdout.read():
            raise RuntimeError("Unexpected exit or output from the graphical launcher.")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()
    if list(base.glob("fission-*")):
        raise RuntimeError("A guest or setup directory survived termination.")


if __name__ == "__main__":
    entry, medium, scratch = sys.argv[1:]
    for cancelled in (True, False):
        exercise(entry, medium, Path(scratch), cancelled)
    print("Setup cancelled without QEMU. Confirmed revised resources, paused and discarded the guest.")
