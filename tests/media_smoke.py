# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Change a private BIOS fixture while its setup window is open."""

import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from saved_smoke import graphical
from snapshot_smoke import save_dialog, setup
from startup_smoke import xdo
from test_saved_session import boot_sector


def exercise(launcher, base):
    image = base / "review.raw"
    image.write_bytes(boot_sector(base) + bytes(512))
    # Record even a short-lived launch. The provider replaces HOME and TMPDIR.
    probe = base / "qemu-system-x86_64"
    probe.write_text('#!/bin/sh\n: > "${0%/*}/unexpected-launch"\nexit 1\n')
    probe.chmod(0o700)
    os.environ["PATH"] = str(base) + os.pathsep + os.environ["PATH"]
    with graphical(launcher, image, base) as desk:
        setup(desk, base, image, "temporary")
        before = image.stat()
        with image.open("r+b") as stream:
            stream.seek(512)
            stream.write(b"changed")
        os.utime(image, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000))
        xdo("key", "v", "s")
        save_dialog("Image changed$")
        if list(base.glob("fission-ny-*/panel")):
            raise RuntimeError("A changed image reached the guest panel.")
        save_dialog("Choose an image for setup$")
    if (base / "unexpected-launch").exists() or list(base.glob("fission-*")):
        raise RuntimeError("A changed image launched QEMU or left guest scratch behind.")
    print("Changed the selected disk in place and cancelled fresh selection without launching QEMU.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=sys.argv[2]) as folder:
        exercise(Path(sys.argv[1]).resolve(), Path(folder).resolve())
