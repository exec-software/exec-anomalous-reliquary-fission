# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Open a generated disc from the library and verify its VGA output on private Xvfb."""

import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
import time

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from preview_smoke import RGB, bands
from snapshot_smoke import setup
from startup_smoke import before_boot, click, wait_panel, window, xdo
from test_saved_session import installer
from uefi_fixture import build_iso


def watch_bios_disc(desk, screen, panel, display):
    geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
    left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
    box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)
    toolbar = (left + width * 321 // 1000, top + height * 808 // 1000,
               left + width * 513 // 1000, top + height * 884 // 1000)

    def change_view(key, view):
        # The panel can advance before Ny paints the next set of controls.
        previous = ImageGrab.grab(bbox=toolbar, xdisplay=display).tobytes()
        xdo("key", key)
        deadline = time.monotonic() + 12
        while desk.poll() is None and time.monotonic() < deadline:
            if (panel.read_text(encoding="ascii").split("|")[13] == view
                    and ImageGrab.grab(bbox=toolbar, xdisplay=display).tobytes() != previous):
                return
            time.sleep(0.05)
        raise RuntimeError(f"The guest never reached {view}.")

    # A running QEMU process alone does not establish that the disc booted.
    change_view("v", "preview")
    change_view("a", "watch")
    deadline = time.monotonic() + 20
    while bands(ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB"))[:3] != RGB:
        if desk.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError("The BIOS disc did not draw its VGA bands in Fission.")
        time.sleep(0.1)
    change_view("Escape", "desk")


def exercise(launcher, base, display, sector):
    folder = base / "Discs"
    folder.mkdir()
    (folder / "A.fission").mkdir()  # The slot numbers must change after filtering.
    (folder / "Broken.iso").write_bytes(b"not a disc")
    dual = build_iso(folder / "Dual.ISO", dual=True)
    disc = folder / "VGA.iso"
    disc.write_bytes(installer(sector))
    originals = {path: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    for path in originals:
        path.chmod(0o400)

    # Count even short-lived launches between setup and the next library scan.
    launches = base / "launches"
    qemu = base / "qemu-system-x86_64"
    executable = shlex.quote(shutil.which(qemu.name))
    qemu.write_text('#!/bin/sh\necho start >> "${0%/*}/launches"\n' + f'exec {executable} "$@"\n')
    qemu.chmod(0o700)
    os.environ["PATH"] = str(base) + os.pathsep + os.environ["PATH"]

    def record(name):
        deadline = time.monotonic() + 30
        while desk.poll() is None and time.monotonic() < deadline:
            for path in base.glob("fission-ny-*/" + name):
                if path.is_file():
                    return path
            time.sleep(0.05)
        raise RuntimeError(f"The {name} window did not appear.")

    def review(selected, modes):
        path = record("setup")
        setup(desk, base, selected, "temporary")
        fields = path.read_text(encoding="ascii").split("|")
        if fields[0] != "iso" or fields[17:] != ["bios", modes] or launches.exists():
            raise RuntimeError(f"Expected an unstarted {modes} disc, saw {fields}.")
        return fields[3]

    with graphical([launcher, "library", folder, "--window"], base) as (desk, screen):
        header, *rows = record("library").read_text(encoding="ascii").splitlines()
        if (header.split("|")[2:4] != ["all", "1"] or rows[1:] != [
                "iso|Broken|-|-|unavailable", "iso|Dual|both|1.5 MiB|ready", "iso|VGA|bios|48.0 KiB|ready"]):
            raise RuntimeError(f"Unexpected ISO library records: {rows}")
        xdo("key", "i", "1")
        click(screen, 300, 296)  # Neither the key nor a click can open the broken disc.
        before_boot(desk, base)
        xdo("key", "2")
        review(dual, "both")
        xdo("key", "Escape")
        listing = record("library")
        screen = window(desk)
        if listing.read_text(encoding="ascii").splitlines()[0].split("|")[2:4] != ["iso", "1"]:
            raise RuntimeError("Cancelling setup lost the ISO filter.")
        xdo("key", "0")
        click(screen, 765, 196)  # ISOs
        click(screen, 300, 409)  # Third filtered row
        if review(disc, "bios") == "kvm":
            xdo("key", "a")
        xdo("key", "v")  # Desk preview
        before_boot(desk, base)
        if launches.exists():
            raise RuntimeError("Browsing or changing the settings started a guest.")
        xdo("key", "s")
        fields = wait_panel(desk, base, "running")
        if fields[1] != "iso" or fields[4] != "tcg" or fields[12] != "temporary":
            raise RuntimeError(f"Unexpected boot from the library: {fields}")
        screen = window(desk)
        panel = record("panel")
        watch_bios_disc(desk, screen, panel, display)
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, 810, 616)

    if launches.read_text() != "start\n" or any(path.read_bytes() != data for path, data in originals.items()):
        raise RuntimeError("Unexpected launch count or changed source disc.")
    print("Verified ISO filtering, cancellation and one explicit TCG boot with visible BIOS output.")


if __name__ == "__main__":
    launcher, work = sys.argv[1:]
    root = Path(work)
    display = ":" + (root / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(root / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")
    with tempfile.TemporaryDirectory(dir=root) as directory:
        exercise(Path(launcher).resolve(), Path(directory), display, (root / "preview.img").read_bytes()[:512])
