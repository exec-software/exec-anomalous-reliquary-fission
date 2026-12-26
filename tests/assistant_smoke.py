# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Drive the desk on the private display set up by desk-smoke.sh."""

import os
from pathlib import Path
import subprocess
import sys
import time


def xdo(*args):
    return subprocess.check_output(["xdotool", *args], text=True, timeout=5).strip()


def wait_for(desk, base, state, review="none", channel="local", notice=None, timeout=22):
    # Read the actual snapshot published after the QMP observation. No
    # diagnostic or model output is exposed on the launcher's stdout.
    deadline = time.monotonic() + timeout
    last = "waiting for the first frame"
    while time.monotonic() < deadline:
        if desk.poll() is not None:
            raise RuntimeError(f"Desk exited early ({desk.returncode})")
        for path in base.glob("fission-ny-*/panel"):
            fields = path.read_text(encoding="ascii").split("|")
            last = fields[5:10]
            if fields[5:7] == [state, review] and fields[9] == channel:
                if notice is None or fields[8] == notice:
                    time.sleep(0.5)
                    return
        time.sleep(0.05)
    raise RuntimeError(f"Expected {state}/{review}/{channel}, saw {last}")


def exercise(desk, base):
    wait_for(desk, base, "running", timeout=150)
    window = xdo("search", "--onlyvisible", "--name", "^Fission$")
    xdo("windowfocus", window)

    def click(x, y):
        xdo("mousemove", "--window", window, str(x), str(y), "sleep", "0.08", "click", "1")

    def ask(text):
        xdo("key", "slash")
        xdo("type", "--delay", "45", text)
        xdo("key", "Return")

    # Change the guest revision while editing. A typed 'p' must stay in
    # the field and must never act as a pause shortcut after an update.
    xdo("key", "slash")
    xdo("type", "--delay", "45", "Please ")
    click(810, 318)
    wait_for(desk, base, "paused", notice="Guest paused.")
    click(810, 318)
    wait_for(desk, base, "running", notice="Guest resumed.")
    xdo("type", "--delay", "45", "pause this guest")
    xdo("key", "Return")
    # A suggestion must leave QEMU running until the operator accepts it.
    wait_for(desk, base, "running", "pause")
    click(1091, 616)
    wait_for(desk, base, "running", notice="Request denied.")
    ask("Please pause this guest")
    wait_for(desk, base, "running", "pause")
    click(810, 616)
    wait_for(desk, base, "paused", notice="Guest paused.")
    # Quitting also needs a separate confirmation in the operator window.
    xdo("key", "p")
    wait_for(desk, base, "running", notice="Guest resumed.")
    xdo("key", "q")
    wait_for(desk, base, "running", "end")
    click(810, 616)
    if desk.wait(timeout=10) or desk.stdout.read():
        raise RuntimeError("Unexpected exit or output on the private assistant route")


def main():
    launcher, image, scratch = sys.argv[1:]
    command = [launcher, "--json", "desk", image, "--accel", "tcg",
               "--assistant", os.environ["FISSION_TEST_MODEL"]]
    desk = subprocess.Popen(command, env=dict(os.environ, TMPDIR=scratch),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    try:
        exercise(desk, Path(scratch))
    finally:
        if desk.poll() is None:
            desk.terminate()
            try:
                desk.wait(timeout=8)
            except subprocess.TimeoutExpired:
                desk.kill()
                desk.wait()
        desk.stdout.close()
    if list(Path(scratch).glob("fission-*")):
        raise RuntimeError("The desk left temporary files behind.")
    print("Local assistant proposed a pause, kept the denied guest running and paused on approval.")


if __name__ == "__main__":
    main()
