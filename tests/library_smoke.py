# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Browse a private folder on Xvfb and return from setup without booting."""

import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from snapshot_smoke import setup
from startup_smoke import before_boot, click, window, xdo
from test_saved_session import boot_sector


def exercise(launcher, base):
    folder = base / "Machine library"
    folder.mkdir(mode=0o700)
    source = base / "Guest.raw"
    original = boot_sector(base) + bytes(512)
    source.write_bytes(original)
    first = folder / "Alpha.fission"
    busy = folder / "Beta.fission"
    snapshot = folder / "Copy.fission-snapshot"
    archive = folder / "Disk.fission-archive"
    extra = folder / "Extra.fission"
    last = folder / "Last.fission"
    for action, medium, target in (("create", source, first), ("snapshot", first, snapshot),
                                    ("archive", first, archive)):
        subprocess.run([launcher, action, medium, target], check=True, stdout=subprocess.DEVNULL, timeout=120)
    machines = (first, busy, extra, last, folder / "Zulu.fission")
    for target in machines[1:]:
        shutil.copytree(first, target)
    (folder / "Broken.fission").mkdir(mode=0o700)

    # Catch even a short-lived launch between two desktop checks.
    probe = base / "qemu-system-x86_64"
    probe.write_text('#!/bin/sh\ntouch "${0%/*}/unexpected-launch"\nexit 1\n')
    probe.chmod(0o700)
    os.environ["PATH"] = str(base) + os.pathsep + os.environ["PATH"]

    def record(name):
        deadline = time.monotonic() + 30
        while desk.poll() is None and time.monotonic() < deadline:
            for path in base.glob("fission-ny-*/" + name):
                if path.is_file():
                    return path
            time.sleep(0.05)
        raise RuntimeError(f"The {name} window did not return.")

    def library(category="all", page=1, state="ready"):
        path = record("library")
        screen = window(desk)
        before_boot(desk, base)
        header, *lines = path.read_text(encoding="ascii").splitlines()
        if header.split("|")[2:4] != [category, str(page)]:
            raise RuntimeError(f"Wrong library filter or page after returning from setup: {header}")
        rows = [line.split("|") for line in lines]
        expected = ["Alpha", "Beta", "Broken", "Copy", "Disk", "Extra", "Last", "Zulu"]
        if ([row[1] for row in rows] != expected or rows[1][-1] != state or rows[2][-1] != "unavailable"):
            raise RuntimeError(f"Unexpected library contents: {rows}")
        return screen

    def review(selected, storage, category="all", page=1):
        record("setup")
        screen = setup(desk, base, selected, storage)
        # The library and setup use separate SDL processes. Wait for focus
        # on the new window before releasing the key that returns to the list.
        xdo("windowfocus", "--sync", screen, "key", "--delay", "100", "Escape")
        return library(category, page)

    lock = os.open(busy, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with graphical([launcher, "library", folder, "--window"], base) as (desk, screen):
            library(state="busy")
            xdo("key", "2", "3", "Return", "s")
            library(state="busy")
            fcntl.flock(lock, fcntl.LOCK_UN)
            # Refresh replaces the record even if the row count is unchanged.
            with record("library").open() as previous:
                xdo("key", "r")
                deadline = time.monotonic() + 30
                while os.fstat(previous.fileno()).st_nlink:
                    if desk.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("Refresh did not retire the original library view.")
                    time.sleep(0.05)
            library()
            xdo("key", "2")
            review(busy, "saved")
            xdo("key", "n", "1")
            review(last, "saved", page=2)
            xdo("key", "p", "1")
            review(first, "saved")
            xdo("key", "m", "4")
            review(extra, "saved", "machine")
            xdo("key", "b", "1")
            review(snapshot, "snapshot", "snapshot")
            xdo("key", "e", "1")
            screen = review(archive, "archive", "archive")
            xdo("key", "0")
            click(screen, 300, 291)
            review(first, "saved")
            xdo("key", "Escape")
    finally:
        os.close(lock)

    if (base / "unexpected-launch").exists() or any((m / "disk.img").read_bytes() != original for m in machines):
        raise RuntimeError("Library browsing launched QEMU or changed a guest disk.")
    print("Verified busy and unavailable rows, refresh, pagination, filters and return from setup without QEMU.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=sys.argv[2]) as work:
        exercise(Path(sys.argv[1]).resolve(), Path(work).resolve())
