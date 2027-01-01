# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Blank installation disks stay private and unpublished until every check passes."""

import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from machine import capacity_bytes, create_machine, open_machine
from media import MediaChanged, open_media
from storage import GIB, StorageError, storage
from test_media import bios_disk, change_payload, hybrid_disc, qcow_header


class InstallDiskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "Install,one.iso"
        self.source.write_bytes(hybrid_disc())
        self.folder = self.base / "Guests"
        self.folder.mkdir(mode=0o700)
        self.target = self.folder / "Lab,format=raw.fission"

    def create(self, capacity=GIB, kind="qcow2", **options):
        with open_media(self.source) as source:
            with create_machine(self.target, source, capacity, disk_format=kind, **options) as disk:
                return disk.kind

    def test_format_option_is_exclusive_to_new_iso_disks(self):
        with patch("machine.subprocess.run") as run:
            for kind in ("", "iso", "qcow2,backing_file=elsewhere", "QCOW2", False):
                with self.subTest(format=kind), self.assertRaises(ValueError):
                    self.create(kind=kind)
            for data in (bios_disk(), qcow_header()):
                self.source.write_bytes(data)
                with open_media(self.source) as source:
                    for kind in ("raw", "qcow2"):
                        with self.subTest(source=source.kind, format=kind), self.assertRaisesRegex(ValueError, "ISO"):
                            self.create(capacity_bytes(source), kind)
            run.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_missing_qemu_img_keeps_raw_creation_and_disk_copies_available(self):
        with patch("machine.shutil.which", return_value=None):
            with self.assertRaisesRegex(StorageError, "qemu-img"):
                self.create()
            self.assertEqual(list(self.folder.iterdir()), [])
            self.assertEqual(self.create(kind="raw"), "raw")
            self.target = self.folder / "Copied.fission"
            self.source.write_bytes(qcow_header())
            self.assertEqual(self.create(1 << 24, None), "qcow2")

    def test_quota_and_capacity_are_checked_before_any_tool_runs(self):
        storage(self.folder, 1)
        with patch("machine.subprocess.run") as run:
            with self.assertRaisesRegex(StorageError, "limit"):
                self.create(2 * GIB)
            for capacity in (0, 512, GIB - 512, 257 * GIB):
                with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                    self.create(capacity)
            run.assert_not_called()
        self.assertEqual(storage(self.folder).used, 0)
        self.assertEqual(list(self.folder.iterdir()), [self.folder / ".fission-quota"])

    @patch("machine.shutil.which", return_value="/usr/bin/qemu-img")
    def test_failed_tool_or_bad_geometry_never_publishes_a_disk(self, _which):
        def wrong_size(args, **kwargs):
            self.assertEqual(args[1], "create")
            fd, = kwargs["pass_fds"]
            os.write(fd, qcow_header())

        for fault in (OSError("cannot run"), subprocess.CalledProcessError(1, "qemu-img"),
                      subprocess.TimeoutExpired("qemu-img", 30), wrong_size, None):
            with self.subTest(fault=fault), patch("machine.subprocess.run", side_effect=fault), \
                    self.assertRaises(StorageError):
                self.create()
            self.assertEqual(list(self.folder.iterdir()), [])

    @unittest.skipUnless(shutil.which("qemu-img"), "Needs qemu-img")
    def test_only_the_unpublished_locked_disk_reaches_the_formatter(self):
        run = subprocess.run
        calls = []

        def observe(args, **kwargs):
            fd, = kwargs["pass_fds"]
            path = f"/proc/self/fd/{fd}"
            self.assertFalse(self.target.exists())
            self.assertEqual(os.fstat(fd).st_mode & 0o777, 0o600)
            with open(path, "rb") as another, self.assertRaises(BlockingIOError):
                fcntl.flock(another, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(args[2:6], ["-q", "-f", "qcow2", path])
            self.assertEqual(args[6:], [str(256 * GIB)] if args[1] == "create" else [])
            calls.append(args[1])
            return run(args, **kwargs)

        original = self.source.read_bytes()
        with patch("machine.subprocess.run", side_effect=observe):
            self.assertEqual(self.create(256 * GIB), "qcow2")
        self.assertEqual(calls, ["create", "check"])
        self.assertEqual(storage(self.folder).used, 256 * GIB)
        self.assertEqual({p.name for p in self.target.iterdir()}, {"disk.qcow2", "machine.fission"})
        with open_machine(self.target) as disk:
            self.assertEqual((disk.kind, disk.size), ("qcow2", 256 * GIB))
            self.assertLess(os.fstat(disk.fd).st_size, GIB)
        self.assertEqual(self.source.read_bytes(), original)

    def test_replaced_disk_name_cannot_publish_a_different_image(self):
        def replace(machine):
            root = Path(f"/proc/self/fd/{machine.directory}")
            disk = root / "disk.img"
            disk.rename(root / "other.img")
            disk.write_bytes(b"replacement")
            disk.chmod(0o600)

        with self.assertRaisesRegex(ValueError, "replaced"):
            self.create(kind="raw", initialize=replace)
        self.assertEqual(list(self.folder.iterdir()), [])

    @unittest.skipUnless(shutil.which("qemu-img"), "Needs qemu-img")
    def test_failed_consistency_check_or_changed_media_discards_staging(self):
        run = subprocess.run

        def fail_check(args, **kwargs):
            if args[1] == "check":
                raise subprocess.CalledProcessError(2, "qemu-img")
            return run(args, **kwargs)

        with patch("machine.subprocess.run", side_effect=fail_check), self.assertRaisesRegex(StorageError, "check"):
            self.create()
        with self.assertRaises(MediaChanged):
            self.create(initialize=lambda _: change_payload(self.source))
        self.assertEqual(list(self.folder.iterdir()), [])
