# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise offline snapshot and recovery dialogs on the test's private display."""

from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from saved_smoke import graphical
from startup_smoke import before_boot, click, window, xdo
from test_saved_session import boot_sector


def setup(desk, base, selected, storage, notice=None):
    screen = window(desk)
    before_boot(desk, base)
    record, = base.glob("fission-ny-*/setup")
    fields = record.read_text(encoding="ascii").split("|")
    if (fields[4], fields[10]) != (selected.name, storage):
        raise RuntimeError(f"Expected {storage} setup for {selected.name}, saw {fields}")
    if notice and notice not in fields[13]:
        raise RuntimeError(f"Missing disk operation result {notice}")
    return screen


def save_dialog(title, destination=None):
    dialog = subprocess.check_output(
        ["xdotool", "search", "--sync", "--onlyvisible", "--name", title], text=True, timeout=15,
    ).strip()
    time.sleep(0.5)
    xdo("windowfocus", dialog)
    if destination is None:
        xdo("key", "Escape")
        return
    xdo("key", "ctrl+a")
    xdo("type", "--delay", "10", str(destination))
    time.sleep(0.4)
    xdo("key", "Return")


def exercise(launcher, base):
    image = base / "original.raw"
    machine = base / "Before.fission"
    backup = base / "Disk copy.fission-snapshot"
    restored = base / "Recovered guest.fission"
    sector = boot_sector(base)
    original = sector + bytes(512)
    image.write_bytes(original)
    subprocess.run([launcher, "create", image, machine], check=True, stdout=subprocess.DEVNULL, timeout=120)
    with graphical(launcher, machine, base) as desk:
        setup(desk, base, machine, "saved")
        xdo("key", "b")
        save_dialog("Save a snapshot")
        screen = setup(desk, base, machine, "saved")
        if any(base.rglob("*.fission-snapshot")):
            raise RuntimeError("Cancelling the snapshot created a copy.")
        click(screen, 460, 136)
        save_dialog("Save a snapshot", backup)
        setup(desk, base, machine, "saved", "Snapshot saved")
        xdo("key", "Escape")

    # Give the source a different second sector before recovering the original.
    disk = machine / "disk.img"
    disk.write_bytes(sector * 2)
    with graphical(launcher, backup / "snapshot.fission", base) as desk:
        setup(desk, base, backup, "snapshot")
        xdo("key", "s")
        setup(desk, base, backup, "snapshot")
        xdo("key", "c")
        # Wait for a new setup rather than sampling the window handling C.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and desk.poll() is None:
            try:
                if any("checksum matched" in p.read_text(encoding="ascii") for p in base.glob("fission-ny-*/setup")):
                    break
            except FileNotFoundError:
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError("Checking the snapshot did not return to recovery.")
        setup(desk, base, backup, "snapshot", "checksum matched")
        existing = set(base.rglob("*.fission"))
        xdo("key", "r")
        save_dialog("Restore a new machine")
        screen = setup(desk, base, backup, "snapshot")
        if set(base.rglob("*.fission")) != existing:
            raise RuntimeError("Cancelling recovery created a machine.")
        click(screen, 810, 652)
        save_dialog("Restore a new machine", restored)
        setup(desk, base, restored, "saved", "Machine restored")
        xdo("key", "Escape")

    copy = restored / "disk.img"
    snapshot = backup / "disk.img"
    if copy.samefile(snapshot) or copy.read_bytes() != original or snapshot.read_bytes() != original:
        raise RuntimeError("The restored guest did not receive an independent copy of the snapshot.")
    if disk.read_bytes() != sector * 2 or list(base.glob("fission-*")):
        raise RuntimeError("Recovery changed the source or left guest scratch behind.")
    print("Cancelled and retried both dialogs. Restored an independent machine without booting.")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
