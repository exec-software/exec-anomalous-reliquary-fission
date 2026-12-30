# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Drive portable backup and recovery on the test's private display."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from saved_smoke import graphical
from snapshot_smoke import setup
from startup_smoke import click, xdo
from test_saved_session import boot_sector


def exercise(launcher, base, volume, *, firmware):
    image = base / "Guest.raw"
    machine = base / "Before.fission"
    snapshot = base / "Snapshot.fission-snapshot"
    archive = volume / "Portable copy.fission-archive"
    second = volume / "Snapshot copy.fission-archive"
    restored = base / "After.fission"
    original = boot_sector(base) + bytes(512)
    image.write_bytes(original)
    for operation, source, target in (("create", image, machine), ("snapshot", machine, snapshot)):
        subprocess.run([launcher, operation, source, target], check=True, stdout=subprocess.DEVNULL, timeout=120)
        if operation == "create" and firmware:
            store = machine / "uefi-vars.fd"
            store.write_bytes(firmware)
            store.chmod(0o600)

    # Only the native dialogs are scripted. The Ny surface, launcher, disk
    # operations and file permissions come from the actual build and volume.
    dialog = base / "zenity"
    dialog.write_text("""#!/bin/sh
printf '%s\\n' "$*" >> "$TMPDIR/dialogs"
case "$1" in
    --file-selection) [ -s "$TMPDIR/pick" ] || exit 1; cat "$TMPDIR/pick" ;;
    --question) [ -e "$TMPDIR/allow" ] ;;
    --progress) cat >/dev/null ;;
    *) exit 2 ;;
esac
""")
    dialog.chmod(0o700)
    probe = base / "qemu-system-x86_64"
    probe.write_text('#!/bin/sh\ntouch "${0%/*}/unexpected-launch"\nexit 1\n')
    probe.chmod(0o700)
    os.environ["PATH"] = str(base) + os.pathsep + os.environ["PATH"]
    with tempfile.NamedTemporaryFile(dir=volume) as trial:
        shared = bool(os.fstat(trial.fileno()).st_mode & 0o044)

    def act(action, destination=None, *, confirm=False):
        (base / "pick").write_text(str(destination) + "\n" if destination else "")
        allow = base / "allow"
        allow.unlink(missing_ok=True)
        if confirm:
            allow.touch()
        log = base / "dialogs"
        log.write_text("")
        # The next review can be identical after a cancelled dialog. Wait
        # for the old setup record to retire before looking for its successor.
        with next(base.glob("fission-ny-*/setup")).open() as old:
            if isinstance(action, tuple):
                click(*action)
            else:
                xdo("key", action)
            deadline = time.monotonic() + 30
            while os.fstat(old.fileno()).st_nlink:
                if time.monotonic() >= deadline or desk.poll() is not None:
                    raise RuntimeError(f"No new setup after {action}.")
                time.sleep(0.05)
        return log

    def export(action, source, mode, destination=None, *, cancel_shared=False):
        question = shared and destination is not None
        log = act(action, destination, confirm=question and not cancel_shared)
        success = destination is not None and not cancel_shared
        screen = setup(desk, base, source, mode, "Archive saved and verified." if success else None)
        dialogs = log.read_text()
        if "Save a portable archive" not in dialogs or dialogs.count("--question") != int(question):
            raise RuntimeError(f"Unexpected archive dialogs {dialogs}")
        if question and ("--default-cancel" not in dialogs or str(destination) not in dialogs):
            raise RuntimeError("Shared storage needs a default-cancel prompt for the selected destination.")
        if not success and list(volume.iterdir()):
            raise RuntimeError("A cancelled export left files on the volume.")
        return screen

    with graphical(launcher, machine / "machine.fission", base) as desk:
        setup(desk, base, machine, "saved")
        screen = export("e", machine, "saved")
        if shared:
            screen = export("e", machine, "saved", archive, cancel_shared=True)
        export((screen, 320, 136), machine, "saved", archive)
        xdo("key", "Escape")
    with graphical(launcher, snapshot / "snapshot.fission", base) as desk:
        screen = setup(desk, base, snapshot, "snapshot")
        export((screen, 460, 136), snapshot, "snapshot", second)
        xdo("key", "Escape")

    packed = archive.read_bytes()
    if second.read_bytes() != packed or set(volume.iterdir()) != {archive, second}:
        raise RuntimeError("The two exports differ or left staging files.")
    with graphical(launcher, archive, base) as desk:
        setup(desk, base, archive, "archive")
        record, = base.glob("fission-ny-*/setup")
        fields = record.read_text(encoding="ascii").split("|")
        if "".join(fields[14:16]) != hashlib.sha256(original).hexdigest():
            raise RuntimeError("Recovery displayed the wrong disk checksum.")
        if (fields[-1] == "uefi-vars") != bool(firmware):
            raise RuntimeError("Recovery misreported the saved UEFI settings.")
        xdo("key", "s")  # Archives have no direct Start action.
        act("c")
        notice = "All archive checksums matched." if firmware else "Archive and disk checksums matched."
        setup(desk, base, archive, "archive", notice)
        log = act("r")
        screen = setup(desk, base, archive, "archive")
        if "Restore a new machine" not in log.read_text() or restored.exists():
            raise RuntimeError("Cancelling recovery did not return to the original archive.")
        act((screen, 810, 652), restored)
        setup(desk, base, restored, "saved", "Machine restored.")
        record, = base.glob("fission-ny-*/setup")
        expected = ["uefi", "both", "uefi-vars"] if firmware else ["bios", "both"]
        if record.read_text(encoding="ascii").split("|")[17:] != expected:
            raise RuntimeError("The first restored setup displayed the wrong firmware.")
        xdo("key", "Escape")

    disks = [folder / "disk.img" for folder in (machine, snapshot, restored)]
    if len({p.stat().st_ino for p in disks}) != 3 or any(p.read_bytes() != original for p in disks):
        raise RuntimeError("Recovery must produce a separate disk and preserve both originals.")
    stores = [disk.with_name("uefi-vars.fd") for disk in disks]
    if firmware:
        if len({p.stat().st_ino for p in stores}) != 3 or any(p.read_bytes() != firmware for p in stores):
            raise RuntimeError("Recovery did not preserve independent UEFI settings.")
    elif any(p.exists() for p in stores):
        raise RuntimeError("Disk-only recovery introduced a firmware store.")
    if archive.read_bytes() != packed or list(base.glob("fission-*")) or (base / "unexpected-launch").exists():
        raise RuntimeError("Recovery changed the archive, left scratch files or launched a guest.")
    print("Exported a machine and snapshot, checked and restored offline. UEFI:", bool(firmware), "Shared:", shared)


if __name__ == "__main__":
    for variables in (b"", os.urandom(4096)):
        with tempfile.TemporaryDirectory(dir=sys.argv[2]) as work:
            with tempfile.TemporaryDirectory(dir=os.getenv("FISSION_TEST_ARCHIVE_DIR", work)) as target:
                exercise(Path(sys.argv[1]).resolve(), Path(work).resolve(), Path(target).resolve(), firmware=variables)
