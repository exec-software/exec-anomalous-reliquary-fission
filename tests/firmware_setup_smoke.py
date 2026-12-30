# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the pre-boot firmware controls on the smoke test's private X server."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from startup_smoke import click, window, xdo


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")

    root = launcher.resolve().parent
    sys.path.insert(0, str(root / "code"))
    from startup import display_command

    runtime = None if (root / "nil.project.nildata").is_file() else root / "runtime"
    with tempfile.TemporaryDirectory(dir=base) as scratch:
        directory = Path(scratch)
        command = display_command(root, directory, runtime)
        settings = directory / "setup"

        def review(storage, firmware, modes, keys, answer, *, variables=False):
            # Static setup records exercise the real Ny window without a
            # disk, a running guest or any privilege to act on the reply.
            profile = "iso" if storage == "temporary" else "anomalous"
            fields = [profile, "512", "1", "tcg", "Lab", "2.0 MiB", "0", "0", "0", "0", storage,
                      "8", "-", "-", "-", "-", "0"]
            if storage == "archive":
                fields.append("1.0 MiB")
            elif storage != "snapshot":
                fields.extend((firmware, modes))
            if variables:
                fields.append("uefi-vars")
            settings.write_text("|".join(fields), encoding="ascii")
            with subprocess.Popen([*command, settings, "--setup"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE) as process:
                try:
                    screen = window(process)
                    geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
                    for key in keys:
                        if key == "click":
                            click(screen, int(geometry["WIDTH"]) * 352 // 1000, int(geometry["HEIGHT"]) * 409 // 1000)
                        else:
                            xdo("key", key)
                    reply, _ = process.communicate(timeout=10)
                finally:
                    if process.poll() is None:
                        process.kill()
            if process.returncode or reply != answer.encode("ascii") + b"\n":
                raise RuntimeError(f"Unexpected {firmware}/{modes} setup result after {keys}: {reply!r}")

        review("temporary", "bios", "both", ("click", "s"), "start 512 1 tcg 0 0 temporary 8 uefi")
        review("saved", "uefi", "both", ("s",), "start 512 1 tcg 0 0 saved 8 uefi")
        review("saved", "uefi", "both", ("f", "s"), "start 512 1 tcg 0 0 saved 8 bios")
        review("temporary", "uefi", "uefi", ("k", "s"), "start 512 1 tcg 0 0 create 8 uefi")
        review("temporary", "bios", "both", ("f", "k", "d", "s"), "start 512 1 tcg 0 0 create 8 remember uefi")
        review("saved", "bios", "both", ("f", "u"), "usage 512 1 tcg 0 0 saved 8 uefi")
        review("temporary", "uefi", "uefi", ("click", "s"), "start 512 1 tcg 0 0 temporary 8 uefi")
        review("temporary", "bios", "bios", ("f", "s"), "start 512 1 tcg 0 0 temporary 8 bios")
        review("temporary", "bios", "both", ("f", "Escape"), "cancel")
        review("saved", "uefi", "both", ("f", "b"), "snapshot 512 1 tcg 0 0 saved 8 bios", variables=True)
        for storage in ("snapshot", "archive"):
            review(storage, None, None, ("f", "s", "r"), f"restore 512 1 tcg 0 0 {storage} 8", variables=True)

        for suffix in ("bios|uefi", "auto|both", "uefi|other"):
            settings.write_text("iso|512|1|tcg|Lab|2.0 MiB|0|0|0|0|temporary|8|-|-|-|-|0|" + suffix, encoding="ascii")
            invalid = subprocess.run([*command, settings, "--setup-once"], stdin=subprocess.DEVNULL,
                                     capture_output=True, timeout=10)
            if not invalid.returncode or invalid.stdout or b"Invalid boot firmware." not in invalid.stderr:
                raise RuntimeError(f"The setup window accepted an invalid firmware offer: {suffix}")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]), Path(sys.argv[2]))
    print("Verified firmware clicks, shortcuts, fixed modes, recovery, cancellation and malformed setup records.")
