# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Search a private disc library on Xvfb and check the actual setup selections."""

import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from snapshot_smoke import setup
from startup_smoke import before_boot, click, window, xdo
from test_saved_session import boot_sector, installer


def exercise(launcher, base):
    folder = base / "Library"
    folder.mkdir()
    first = folder / "Alpine.iso"
    discs = [folder / f"Linux Mint 1.0-{i}.ISO" for i in range(1, 8)]
    image = installer(boot_sector(base))
    for path in [first, *discs]:
        path.write_bytes(image)
        path.chmod(0o400)
    (folder / "Linux Mint 1.0-3.fission").mkdir()  # Changes the page boundary on All.
    query = "mint 1.0-"

    def wait_for(name, header=None):
        deadline = time.monotonic() + 30
        while desk.poll() is None and time.monotonic() < deadline:
            for path in base.glob("fission-ny-*/" + name):
                try:
                    record = path.read_text(encoding="ascii").splitlines()
                except FileNotFoundError:
                    continue  # Refresh replaces the library record.
                if record and (header is None or record[0].split("|")[2:] == header):
                    return
            time.sleep(0.05)
        raise RuntimeError(f"Missing {name} view with {header}.")

    def listing(page, text=query):
        wait_for("library", ["iso", str(page), "0"] + ([text] if text else []))
        screen = window(desk)
        before_boot(desk, base)
        return screen

    def review(expected):
        xdo("key", "1")
        wait_for("setup")
        screen = setup(desk, base, expected, "temporary")
        xdo("windowfocus", "--sync", screen, "key", "Escape")

    with graphical([launcher, "library", folder, "--window"], base) as (desk, screen):
        xdo("key", "f")
        # Both old and new first rows are selectable. Editing must cancel the press.
        xdo("mousemove", "--window", screen, "300", "296", "mousedown", "1")
        xdo("type", "--delay", "60", query)  # Includes tab, page, theme and row shortcuts.
        xdo("mouseup", "1", "key", "Return")
        click(screen, 765, 196)  # ISOs
        xdo("key", "n", "r")
        listing(2)
        review(discs[-1])
        screen = listing(2)
        click(screen, 640, 132)  # Edit the retained query and cross an empty result set.
        xdo("key", "x", "Return", "1", "slash", "BackSpace", "Return")
        review(discs[0])
        listing(1)
        xdo("key", "Escape")
        review(first)
        listing(1, "")
        xdo("key", "n", "f", "Escape", "r")
        listing(2, "")  # Leaving an untouched field keeps the current page.
        xdo("key", "Escape")
    print("Verified live search, pointer cancellation, filtered pages, refresh, setup return and clearing.")


if __name__ == "__main__":
    launcher, work = sys.argv[1:]
    root = Path(work)
    display = ":" + (root / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(root / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")
    with tempfile.TemporaryDirectory(dir=root) as directory:
        exercise(Path(launcher).resolve(), Path(directory))
