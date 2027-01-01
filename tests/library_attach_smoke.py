# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Attach a searched disc to a saved machine, then observe its VGA output on private Xvfb."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from iso_library_smoke import watch_bios_disc
from startup_smoke import before_boot, click, wait_panel, window, xdo
from test_saved_session import boot_sector, installer


def exercise(launcher, base, display, sector):
    folder = base / "Library"
    folder.mkdir()
    machine = folder / "Lab VM.fission"
    source = base / "disk.raw"
    original = boot_sector(base) + bytes(512)
    source.write_bytes(original)
    subprocess.run([launcher, "create", source, machine], check=True, stdout=subprocess.DEVNULL, timeout=120)
    (folder / "Broken.iso").write_bytes(b"incomplete")
    disc = folder / "Rescue 1.ISO"
    disc.write_bytes(installer(sector))
    disc.chmod(0o400)

    def record(name, expected):
        deadline = time.monotonic() + 30
        while desk.poll() is None and time.monotonic() < deadline:
            for path in base.glob("fission-ny-*/" + name):
                try:
                    lines = path.read_text(encoding="ascii").splitlines()
                except FileNotFoundError:
                    continue
                if lines and expected(lines[0].split("|")):
                    window(desk)
                    before_boot(desk, base)
                    return lines
            time.sleep(0.05)
        raise RuntimeError(f"Missing expected {name} record.")

    def picker(query=""):
        header = ["attach", "1", "0"] + ([query] if query else [])
        _, *rows = record("library", lambda fields: fields[2:] == header)
        if rows != ["iso|Broken|-|-|unavailable", "iso|Rescue 1|bios|48.0 KiB|ready"]:
            raise RuntimeError(f"Unexpected installer choices: {rows}")

    def review(attached=False, memory="256"):
        cd = disc.name if attached else "-"
        line, = record("setup", lambda fields: fields[12:13] == [cd])
        fields = line.split("|")
        modes = ["bios", "bios" if attached else "both"]
        if (fields[4] != machine.name or fields[10] != "saved" or fields[1] != memory or fields[17:] != modes):
            raise RuntimeError(f"Unexpected machine or installer settings: {fields}")
        return fields[3]

    with graphical([launcher, "library", folder, "--window"], base) as (desk, _):
        xdo("key", "m", "f")
        xdo("type", "--delay", "60", "lab")
        xdo("key", "Return", "1")
        review()
        xdo("key", "m", "i")
        picker()
        xdo("key", "Escape")
        review(memory="512")
        xdo("key", "i")
        picker()
        xdo("key", "1")  # The first, damaged disc must stay unavailable.
        click(window(desk), 300, 352)  # Second ISO row
        review(True, "512")
        xdo("key", "i")
        review(memory="512")
        xdo("key", "Escape")
        record("library", lambda fields: fields[2:] == ["machine", "1", "0", "lab"])

        # Start only after a fresh machine selection and a second explicit attachment.
        xdo("key", "1")
        review()
        xdo("key", "i")
        picker()
        xdo("key", "f")
        xdo("type", "--delay", "60", "cue 1")
        xdo("key", "Return", "r")
        picker("cue 1")
        xdo("key", "1")
        if review(True) == "kvm":
            xdo("key", "a")
        xdo("key", "v", "s")
        fields = wait_panel(desk, base, "running")
        if fields[4] != "tcg" or fields[12] != "saved":
            raise RuntimeError(f"Unexpected boot from attached disc: {fields}")
        screen = window(desk)
        panel, = base.glob("fission-ny-*/panel")
        watch_bios_disc(desk, screen, panel, display)
        xdo("key", "p")
        wait_panel(desk, base, "paused")
        xdo("key", "q")
        wait_panel(desk, base, "paused", "force")
        click(screen, 810, 616)

    if (machine / "disk.img").read_bytes() != original or disc.read_bytes() != installer(sector):
        raise RuntimeError("The rescue session changed the saved disk or its installer.")
    print("Verified installer search, cancel, eject, library return and an attached BIOS boot on TCG.")


if __name__ == "__main__":
    launcher, work = sys.argv[1:]
    root = Path(work)
    display = ":" + (root / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(root / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")
    with tempfile.TemporaryDirectory(dir=root) as directory:
        exercise(Path(launcher).resolve(), Path(directory), display, (root / "preview.img").read_bytes()[:512])
