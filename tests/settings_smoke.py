# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Save and reset machine defaults on the test's private X display."""

from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from saved_smoke import focus_dialog, graphical
from startup_smoke import before_boot, window, xdo
from test_saved_session import boot_sector


def review(desk, base, machine, memory, cpus, notice=None, *, firmware="bios"):
    if notice:
        # The previous SDL window can remain visible after the keypress.
        # Wait for the new setup record before finding and focusing its window.
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and desk.poll() is None:
            try:
                if any(notice in p.read_text(encoding="ascii") for p in base.glob("fission-ny-*/setup")):
                    break
            except FileNotFoundError:
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError(f"Setup did not report {notice}.")
    window(desk)
    before_boot(desk, base)
    record, = base.glob("fission-ny-*/setup")
    fields = record.read_text(encoding="ascii").split("|")
    if (fields[4], fields[10]) != (machine.name, "saved"):
        raise RuntimeError(f"Expected the saved machine {machine.name}, saw {fields}")
    if fields[1:3] != [str(memory), str(cpus)] or (notice and notice not in fields[13]):
        raise RuntimeError(f"Expected {memory} MiB, {cpus} vCPUs and notice {notice!r}, saw {fields}")
    if fields[17:] != [firmware, "both"]:
        raise RuntimeError(f"Expected the one-boot choice {firmware}, saw {fields[17:]}")


def exercise(launcher, base):
    image = base / "resources.raw"
    machine = base / "Settings test.fission"
    original = boot_sector(base) + bytes(512)
    image.write_bytes(original)
    subprocess.run([launcher, "create", image, machine], check=True, stdout=subprocess.DEVNULL, timeout=120)

    with graphical(launcher, machine, base) as desk:
        review(desk, base, machine, 256, 1)
        # Keep UEFI through setup dialogs, but save only the resource choices.
        xdo("key", "m", "c", "f", "d")
        review(desk, base, machine, 512, 2, "Defaults saved", firmware="uefi")
        xdo("key", "m", "o")
        focus_dialog("Choose an image for setup")
        xdo("key", "Escape")
        review(desk, base, machine, 1024, 2, "apply once", firmware="uefi")
        xdo("key", "Escape")

    with graphical(launcher, machine / "machine.fission", base) as desk:
        review(desk, base, machine, 512, 2)
        xdo("key", "m", "Escape")

    with graphical(launcher, machine, base) as desk:
        review(desk, base, machine, 512, 2)
        xdo("key", "r")
        review(desk, base, machine, 256, 1, "Defaults reset")
        xdo("key", "Escape")

    with graphical(launcher, machine, base) as desk:
        review(desk, base, machine, 256, 1)
        xdo("key", "Escape")

    if (machine / "disk.img").read_bytes() != original or image.read_bytes() != original:
        raise RuntimeError("Editing settings changed the disk or source image.")
    if list(base.glob("fission-*")):
        raise RuntimeError("Closing settings left guest scratch behind.")
    print("Reopening kept saved resources and reset firmware. Defaults reset without starting a guest.")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
