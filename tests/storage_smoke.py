# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Review a folder limit and refuse an extra snapshot on the private display."""

import json
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from saved_smoke import graphical
from snapshot_smoke import save_dialog
from startup_smoke import before_boot, click, window, xdo
from test_saved_session import boot_sector


SIZE = 512 * 1024 ** 2


def review(desk, base, selected, limit=None):
    # Setup and folder usage share a title. Wait for the new record
    # before focusing the next window, even when the first one lingers.
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline and desk.poll() is None:
        for record in base.glob("fission-ny-*/setup"):
            try:
                fields = record.read_text(encoding="ascii").split("|")
            except FileNotFoundError:
                continue
            setup_length = 17 if selected.suffix == ".fission-snapshot" else 19
            if len(fields) != (setup_length if limit is None else 24):
                continue
            screen = window(desk)
            before_boot(desk, base)
            if fields[4] != selected.name:
                raise RuntimeError(f"Expected setup for {selected.name}, saw {fields}")
            if limit is not None:
                expected = [selected.parent.name, "1", "1", str(SIZE), str(SIZE), str(limit)]
                if fields[17:23] != expected or not fields[23].isdigit():
                    raise RuntimeError(f"Unexpected folder usage record {fields[17:]}")
            return screen
        time.sleep(0.1)
    raise RuntimeError(f"Missing review for {selected.name} with limit {limit}.")


def exercise(launcher, base):
    folder = base / "Storage lab"
    folder.mkdir(mode=0o700)
    machine = folder / "Lab.fission"
    snapshot = folder / "First.fission-snapshot"
    extra = folder / "Second.fission-snapshot"
    image = base / "sparse.img"
    with image.open("wb") as stream:
        stream.write(boot_sector(base))
        stream.truncate(SIZE)

    def check_limit(limit):
        info = json.loads(subprocess.check_output([launcher, "--json", "storage", folder], timeout=15))
        if (info["limit_bytes"], info["used_bytes"], info["machines"], info["snapshots"]) != (limit, 2 * SIZE, 1, 1):
            raise RuntimeError(f"Unexpected stored quota or usage {info}")

    subprocess.run([launcher, "create", image, machine], check=True, stdout=subprocess.DEVNULL, timeout=120)
    subprocess.run([launcher, "snapshot", machine, snapshot], check=True, stdout=subprocess.DEVNULL, timeout=60)
    with graphical(launcher, machine, base) as desk:
        review(desk, base, machine)
        xdo("key", "u")
        review(desk, base, machine, 0)
        xdo("key", "bracketright", "Escape")
        screen = review(desk, base, machine)
        check_limit(None)

        click(screen, 175, 136)  # Folder usage.
        review(desk, base, machine, 0)
        xdo("key", "bracketright", "a")
        review(desk, base, machine)
        check_limit(2 * SIZE)

        xdo("key", "b")
        save_dialog("Save a snapshot", extra)
        save_dialog("Disk operation failed")
        review(desk, base, machine)
        if extra.exists():
            raise RuntimeError("A refused snapshot was published.")
        check_limit(2 * SIZE)
        xdo("key", "Escape")

    with graphical(launcher, snapshot / "snapshot.fission", base) as desk:
        review(desk, base, snapshot)
        xdo("key", "u")
        screen = review(desk, base, snapshot, 1)
        xdo("key", "bracketleft")
        click(screen, 810, 652)  # Apply.
        review(desk, base, snapshot)
        check_limit(None)
        xdo("key", "Escape")

    if list(base.glob("fission-*")):
        raise RuntimeError("Closing folder usage left guest scratch behind.")
    print("Cancelled and applied a folder limit, refused an extra snapshot and cleared the limit without booting.")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
