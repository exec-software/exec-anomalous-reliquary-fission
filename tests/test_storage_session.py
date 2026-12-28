# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise aggregate storage accounting across independent launcher processes."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_media import hybrid_disc, qcow_header
from test_saved_session import LAUNCHER


GIB = 1024 ** 3


class StorageSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder = self.base / "Test machines"
        self.folder.mkdir(mode=0o700)
        self.marker = self.folder / ".fission-quota"
        # Offline operations must work without a compiler, SDK or QEMU on PATH.
        (self.base / "python3").symlink_to(sys.executable)
        self.offline = dict(PATH=str(self.base), HOME=str(self.base), NIL_SDK=str(self.base / "absent"))

    def invoke(self, *args, refused=False):
        result = subprocess.run([LAUNCHER, "--json", *args], cwd=self.base,
                                env=None if args[0] == "create" else self.offline,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        if refused:
            self.assertIn(result.returncode, (1, 2), (args, result.stderr))
            self.assertEqual(result.stdout, "")
            return result.stderr
        self.assertEqual(result.returncode, 0, (args, result.stderr))
        return json.loads(result.stdout)

    def usage(self, *options, machines=0, snapshots=0, disks=0, copies=0, limit=None):
        row = self.invoke("storage", self.folder, *options)
        used = disks + copies
        self.assertEqual(row["event"], "storage")
        self.assertEqual((row["machines"], row["snapshots"]), (machines, snapshots))
        self.assertEqual((row["machine_bytes"], row["snapshot_bytes"]), (disks, copies))
        self.assertEqual((row["used_bytes"], row["limit_bytes"]), (used, limit))
        self.assertEqual(row["remaining_bytes"], None if limit is None else max(0, limit - used))
        self.assertIs(row["over_limit"], limit is not None and used > limit)
        self.assertIs(type(row["available_bytes"]), int)
        self.assertGreaterEqual(row["available_bytes"], 0)

    def test_bounds_and_clear_leave_ordinary_folders_unmetered(self):
        self.usage()
        self.assertEqual(list(self.folder.iterdir()), [])
        self.usage("--limit", "65536", limit=65536 * GIB)
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
        before = self.marker.read_bytes()
        for invalid in ("0", "1.5", "65537", "-1", "1GiB"):
            with self.subTest(invalid=invalid):
                self.invoke("storage", self.folder, "--limit", invalid, refused=True)
                self.assertEqual(self.marker.read_bytes(), before)
        self.invoke("storage", self.folder, "--limit", "1", "--clear", refused=True)
        self.usage(limit=65536 * GIB)
        self.usage("--clear")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_snapshot_and_recovery_charge_virtual_bytes_in_the_destination(self):
        # Start with an older saved machine. Its tiny qcow2 file describes
        # a 512 MiB disk, so a single independent snapshot fills 1 GiB.
        machine = self.folder / "Lab.fission"
        machine.mkdir(mode=0o700)
        half = GIB // 2
        data = qcow_header()
        data[24:32] = half.to_bytes(8, "big")
        disk = machine / "disk.qcow2"
        disk.write_bytes(data)
        marker = machine / "machine.fission"
        marker.write_text(f"fission.machine.v1 qcow2 {half}\n", encoding="ascii")
        disk.chmod(0o600)
        marker.chmod(0o600)
        backup = self.folder / "Backup.fission-snapshot"
        copy = self.folder / "Recovered.fission"
        self.usage("--limit", "1", machines=1, disks=half, limit=GIB)
        with disk.open("rb") as busy:
            fcntl.flock(busy, fcntl.LOCK_EX)
            self.usage(machines=1, disks=half, limit=GIB)
            self.invoke("snapshot", marker, backup, refused=True)
            self.assertFalse(backup.exists())
        self.invoke("snapshot", marker, backup)
        self.usage(machines=1, snapshots=1, disks=half, copies=half, limit=GIB)
        before = set(self.folder.iterdir())
        self.invoke("restore", backup, copy, refused=True)
        self.invoke("snapshot", machine, self.folder / "Extra.fission-snapshot", refused=True)
        self.assertEqual(set(self.folder.iterdir()), before)

        # A move changes both folders' totals without updating any ledger.
        other = self.folder / "Archive"
        other.mkdir(mode=0o700)
        moved = backup.rename(other / backup.name)
        self.usage(machines=1, disks=half, limit=GIB)
        self.assertEqual(self.invoke("storage", other)["used_bytes"], half)
        self.invoke("restore", moved, copy)
        moved.rename(backup)
        self.usage(machines=2, snapshots=1, disks=GIB, copies=half, limit=GIB)
        self.invoke("restore", backup, self.folder / "Extra.fission", refused=True)
        # An over-limit source can still be recovered to another folder.
        self.invoke("restore", backup, other / copy.name)
        self.assertEqual((other / copy.name / "disk.qcow2").read_bytes(), data)
        self.usage("--limit", "2", machines=2, snapshots=1, disks=GIB, copies=half, limit=2 * GIB)
        self.invoke("storage", self.folder, "--limit", "1", refused=True)
        self.usage(machines=2, snapshots=1, disks=GIB, copies=half, limit=2 * GIB)
        self.usage("--clear", machines=2, snapshots=1, disks=GIB, copies=half)
        self.assertEqual((copy / "disk.qcow2").read_bytes(), data)

    def test_create_counts_the_full_sparse_installer_disk(self):
        result = subprocess.run([LAUNCHER, "--json", "status"], capture_output=True, timeout=15)
        status = json.loads(result.stdout)
        if not (status["nil_sdk"] or status.get("native_planner")):
            self.skipTest("Set NIL_SDK or FISSION_LAUNCHER to create a machine")
        iso = self.base / "installer.iso"
        iso.write_bytes(hybrid_disc())
        machine = self.folder / "Installer.fission"
        self.usage("--limit", "1", limit=GIB)
        self.invoke("create", iso, machine, "--capacity", "2", refused=True)
        self.assertEqual(list(self.folder.iterdir()), [self.marker])
        self.invoke("create", iso, machine, "--capacity", "1")
        self.assertLess((machine / "disk.img").stat().st_blocks * 512, GIB)
        self.usage(machines=1, disks=GIB, limit=GIB)
        self.usage("--clear", machines=1, disks=GIB)
        self.invoke("create", iso, self.folder / "Second.fission", "--capacity", "2")
        self.usage(machines=2, disks=3 * GIB)
