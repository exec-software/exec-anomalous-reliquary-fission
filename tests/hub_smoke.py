# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Filter a private development hub on Xvfb and cancel real setup windows."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from snapshot_smoke import setup
from startup_smoke import before_boot, window, xdo
from test_media import bios_disk, hybrid_disc


def exercise(launcher, base):
    command = [launcher, "hub", "--store", base / "private hub"]
    sdk = base / "empty SDK"
    sdk.mkdir(mode=0o700)
    os.environ["ANDROID_HOME"] = str(sdk)
    linux = base / "Linux.raw"
    anomalous = base / "Images" / "Anomalous.img"
    windows = base / "Windows.iso"
    anomalous.parent.mkdir()
    originals = {linux: bios_disk(), anomalous: bios_disk() + bytes(512), windows: hybrid_disc(efi=True)}
    for path, data in originals.items():
        path.write_bytes(data)
        path.chmod(0o400)
        subprocess.run([*command, "add", path.stem.lower(), path, "--name", path.name],
                       check=True, stdout=subprocess.DEVNULL, timeout=30)

    # Catch even a short-lived launch between two checks of the desk process.
    probe = base / "qemu-system-x86_64"
    probe.write_text('#!/bin/sh\ntouch "${0%/*}/unexpected-launch"\nexit 1\n')
    probe.chmod(0o700)
    os.environ["PATH"] = str(base) + os.pathsep + os.environ["PATH"]

    def wait_for(view):
        deadline = time.monotonic() + 30
        while desk.poll() is None and time.monotonic() < deadline:
            for path in base.glob("fission-ny-*/" + view):
                if path.is_file():
                    return path
            time.sleep(0.05)
        raise RuntimeError(f"Missing {view} view in the development hub.")

    def verify_hub(record, category):
        before_boot(desk, base)
        header, *lines = record.read_text(encoding="ascii").splitlines()
        rows = [line.split("|") for line in lines]
        labels = [(path.stem.lower(), path.name) for path in originals]
        if header != f"{category}|1|0" or [(row[0], row[1]) for row in rows] != labels:
            raise RuntimeError(f"Unexpected hub filter or inventory: {header}, {rows}")

    with graphical([*command, "--window"], base) as (desk, screen):
        verify_hub(wait_for("hub"), "all")
        # Slot one means a different image under each filter. All restores
        # the cross-platform order, with Windows back in slot three.
        for key, slot, expected in (("w", "1", windows), ("a", "1", anomalous),
                                    ("l", "1", linux), ("0", "3", windows)):
            xdo("windowfocus", "--sync", screen, "key", "--delay", "100", key, slot)
            wait_for("setup")
            review = setup(desk, base, expected, "temporary")
            xdo("windowfocus", "--sync", review, "key", "Escape")
            record = wait_for("hub")
            screen = window(desk)
            verify_hub(record, "all" if key == "0" else expected.stem.lower())
        xdo("key", "Escape")

    if (base / "unexpected-launch").exists() or any(path.read_bytes() != data for path, data in originals.items()):
        raise RuntimeError("Hub browsing launched QEMU or changed source media.")
    print("Verified hub filters, setup selection and return after cancellation without launching QEMU.")


if __name__ == "__main__":
    launcher, work = sys.argv[1:]
    root = Path(work)
    display = ":" + (root / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(root / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")
    with tempfile.TemporaryDirectory(dir=root) as directory:
        exercise(Path(launcher).resolve(), Path(directory))
