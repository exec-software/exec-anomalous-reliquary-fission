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

        def review(storage, firmware, modes, keys, answer, *, variables=False, profile=None, cdrom="-", qcow2=False):
            # Static setup records exercise the real Ny window without a
            # disk, a running guest or any privilege to act on the reply.
            profile = profile or ("iso" if storage in ("temporary", "create") else "anomalous")
            fields = [profile, "512", "1", "tcg", "Lab", "2.0 MiB", "0", "0", "0", "0", storage,
                      "8", cdrom, "-", "-", "-", "0"]
            if storage == "archive":
                fields.append("1.0 MiB")
            elif storage != "snapshot":
                fields.extend((firmware, modes))
            if variables:
                fields.append("uefi-vars")
            if qcow2:
                fields.append("qcow2")
            settings.write_text("|".join(fields), encoding="ascii")
            with subprocess.Popen([*command, settings, "--setup"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE) as process:
                try:
                    screen = window(process)
                    geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
                    for key in keys:
                        if isinstance(key, tuple):
                            x, y = key
                            click(screen, int(geometry["WIDTH"]) * x // 1000, int(geometry["HEIGHT"]) * y // 1000)
                        else:
                            xdo("key", key)
                    reply, _ = process.communicate(timeout=10)
                finally:
                    if process.poll() is None:
                        process.kill()
            if process.returncode or reply != answer.encode("ascii") + b"\n":
                raise RuntimeError(f"Unexpected {firmware}/{modes} setup result after {keys}: {reply!r}")

        firmware = (352, 409)
        disk_format = (352, 169)
        attach = (361, 817)
        review("temporary", "bios", "both", (firmware, "s"), "start 512 1 tcg 0 0 temporary 8 uefi")
        review("saved", "uefi", "both", ("s",), "start 512 1 tcg 0 0 saved 8 uefi")
        review("saved", "uefi", "both", ("f", "s"), "start 512 1 tcg 0 0 saved 8 bios")
        review("temporary", "uefi", "uefi", ("k", "s"), "start 512 1 tcg 0 0 create 8 uefi")
        review("temporary", "bios", "both", ("f", "k", "d", "s"), "start 512 1 tcg 0 0 create 8 remember uefi")
        review("saved", "bios", "both", ("f", "u"), "usage 512 1 tcg 0 0 saved 8 uefi")
        review("temporary", "uefi", "uefi", (firmware, "s"), "start 512 1 tcg 0 0 temporary 8 uefi")
        review("temporary", "bios", "bios", ("f", "s"), "start 512 1 tcg 0 0 temporary 8 bios")
        review("temporary", "bios", "both", ("f", "Escape"), "cancel")
        review("saved", "uefi", "both", ("f", "b"), "snapshot 512 1 tcg 0 0 saved 8 bios", variables=True)
        for storage in ("snapshot", "archive"):
            review(storage, None, None, ("f", "s", "r"), f"restore 512 1 tcg 0 0 {storage} 8", variables=True)

        review("temporary", "bios", "both", ("k", disk_format, "d", "f", "s"),
               "start 512 1 tcg 0 0 create 8 remember uefi qcow2")
        review("temporary", "bios", "bios", ("k", "q", "o"), "choose 512 1 tcg 0 0 create 8 bios qcow2")
        review("create", "uefi", "uefi", ("s",), "start 512 1 tcg 0 0 create 8 uefi qcow2", qcow2=True)
        review("create", "uefi", "uefi", ("q", "s"), "start 512 1 tcg 0 0 create 8 uefi", qcow2=True)
        review("temporary", "bios", "bios", ("k", "q", "k", "k", "s"), "start 512 1 tcg 0 0 create 8 bios")
        review("temporary", "bios", "both", ("k", "q", "s"), "start 512 1 tcg 0 0 create 8 bios", profile="lambda")
        review("saved", "bios", "both", (attach,), "cdrom 512 1 tcg 0 0 saved 8 bios", profile="lambda")
        review("saved", "uefi", "uefi", ("i",), "cdrom 512 1 tcg 0 0 saved 8 uefi",
               profile="lambda", variables=True, cdrom="Install.iso")

        # Press each increase key once past the limit. The controls should stop there.
        largest = ("k",) + ("bracketright",) * 6 + ("m",) * 6 + ("c",) * 8
        review("temporary", "bios", "both", largest + ("s",), "start 16384 8 tcg 0 0 create 256 bios")

        for suffix in ("bios|uefi", "auto|both", "uefi|other"):
            settings.write_text("iso|512|1|tcg|Lab|2.0 MiB|0|0|0|0|temporary|8|-|-|-|-|0|" + suffix, encoding="ascii")
            invalid = subprocess.run([*command, settings, "--setup-once"], stdin=subprocess.DEVNULL,
                                     capture_output=True, timeout=10)
            if not invalid.returncode or invalid.stdout or b"Invalid boot firmware." not in invalid.stderr:
                raise RuntimeError(f"The setup window accepted an invalid firmware offer: {suffix}")
        for profile, storage in (("iso", "temporary"), ("lambda", "create"), ("anomalous", "saved")):
            settings.write_text(f"{profile}|512|1|tcg|Lab|2.0 MiB|0|0|0|0|{storage}|8|-|-|-|-|0|bios|both|qcow2",
                                encoding="ascii")
            invalid = subprocess.run([*command, settings, "--setup-once"], stdin=subprocess.DEVNULL,
                                     capture_output=True, timeout=10)
            if not invalid.returncode or invalid.stdout or b"Invalid disk format." not in invalid.stderr:
                raise RuntimeError(f"The setup window accepted a disk format for {profile}/{storage}.")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]), Path(sys.argv[2]))
    print("Verified firmware, ISO disk formats, attach and eject, recovery and malformed setup records.")
