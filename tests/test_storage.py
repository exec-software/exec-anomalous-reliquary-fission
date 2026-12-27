# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Folder quota invariants at disk publication and operator review."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))

import machine
from machine import create_machine, create_snapshot, open_machine, open_snapshot, restore_snapshot
from media import open_media
from provider import Refused
from startup import Choice, review_folder, review_machine
from storage import GIB, StorageError, Usage, storage


class FolderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Test | lab"
        self.folder.mkdir(mode=0o700)
        self.source = self.root / "Tiny.img"
        self.source.write_bytes(bytes(510) + b"\x55\xaa")
        self.marker = self.folder / ".fission-quota"
        self.machine = self.folder / "Lab.fission"
        self.second = self.folder / "Second.fission"
        self.snapshot = self.folder / "Before.fission-snapshot"

    def create(self, target=None):
        with open_media(self.source) as source, create_machine(target or self.machine, source, source.size):
            pass

    def test_summary_does_not_round_capacity_up_to_a_disk_that_would_not_fit(self):
        row = Usage(3, 1, 8 * GIB + 16 * 1024 ** 2, 6 * GIB, 16, 0)
        self.assertIn("1 GiB 1008 MiB remaining", row.summary())
        self.assertIn("14 GiB 16 MiB", row.summary())
        almost = Usage(1, 0, 512, 0, 2, 0)
        self.assertIn("1 GiB 1023 MiB+ remaining", almost.summary())
        self.assertEqual(almost.details()["remaining_bytes"], 2 * GIB - 512)

    def test_reservation_includes_publication_but_excludes_the_live_session(self):
        with self.source.open("r+b") as source:
            source.truncate(GIB)
        storage(self.folder, 1)
        publish = machine._publish

        def concurrent(*args):
            # Race for the same remaining GiB just before the atomic rename.
            with self.assertRaisesRegex(StorageError, "in progress"):
                self.create(self.second)
            with self.assertRaisesRegex(StorageError, "in progress"):
                storage(self.folder, 0)
            publish(*args)

        with patch("machine._publish", side_effect=concurrent), open_media(self.source) as source, \
                create_machine(self.machine, source, source.size):
            self.assertEqual(storage(self.folder).used, GIB)
            with patch("machine._copy_disk") as copy, self.assertRaisesRegex(StorageError, "exceed"):
                self.create(self.second)
            copy.assert_not_called()
        self.assertEqual(set(self.folder.iterdir()), {self.machine, self.marker})

    def test_first_limit_cannot_race_an_unmetered_publication(self):
        def initialize(disk):
            with self.assertRaisesRegex(StorageError, "in progress"):
                storage(self.folder, 1)

        with open_media(self.source) as source, create_machine(self.machine, source, source.size, initialize=initialize):
            self.assertFalse(self.marker.exists())
            self.assertEqual(storage(self.folder, 1).used, source.size)

    def test_policy_write_is_atomic_and_failed_disk_does_not_hold_capacity(self):
        storage(self.folder, 1)
        original = self.marker.read_bytes()
        for operation in ("storage.os.replace", "storage.os.fsync"):
            with patch(operation, side_effect=OSError("write failed")), self.assertRaises(OSError):
                storage(self.folder, 3)
            self.assertEqual(self.marker.read_bytes(), original)
            self.assertEqual(list(self.folder.iterdir()), [self.marker])
        with patch("machine._publish", side_effect=OSError("move failed")), self.assertRaises(OSError):
            self.create()
        self.assertEqual(storage(self.folder).used, 0)
        self.create()
        self.assertEqual(storage(self.folder).used, 512)

    def test_bad_policy_never_gets_replaced_or_treated_as_unlimited(self):
        for row in (b"", b"fission.quota.v1 0\n", b"fission.quota.v1 01\n", b"fission.quota.v1 65537\n",
                    b"fission.quota.v1 1\nextra", b"fission.quota.v2 1\n", b"fission.quota.v1 1\0\n"):
            self.marker.write_bytes(row)
            self.marker.chmod(0o600)
            for operation in (self.create, lambda: storage(self.folder, 0), lambda: storage(self.folder, 3)):
                with self.subTest(row=row), self.assertRaises(StorageError):
                    operation()
                self.assertEqual(self.marker.read_bytes(), row)
        self.assertFalse(self.machine.exists())

    def test_private_files_only_and_no_link_traversal(self):
        storage(self.folder, 1)
        alias = self.root / "alias"
        alias.symlink_to(self.folder)
        with self.assertRaises(OSError):
            storage(alias, 0)
        original = self.marker.rename(self.root / "original")
        for inject in (lambda: self.marker.symlink_to(original), lambda: os.link(original, self.marker),
                       lambda: os.mkfifo(self.marker), lambda: self.marker.touch()):
            inject()
            with self.assertRaises(StorageError):
                self.create()
            with self.assertRaises(StorageError):
                storage(self.folder, 0)
            self.marker.unlink()
        self.assertEqual(original.read_bytes(), b"fission.quota.v1 1\n")

    def test_bad_sibling_blocks_admission_but_not_recovery_elsewhere(self):
        storage(self.folder, 1)
        self.create()
        with open_machine(self.machine) as disk:
            create_snapshot(self.snapshot, disk)
        (self.machine / "disk.img").write_bytes(b"")
        with open_snapshot(self.snapshot) as snap:
            with self.assertRaises(StorageError), restore_snapshot(self.second, snap):
                self.fail("Published into a folder with ambiguous usage")
            with restore_snapshot(self.root / self.second.name, snap) as recovered:
                self.assertEqual(os.pread(recovered.fd, 512, 0), self.source.read_bytes())
        self.assertFalse(self.second.exists())

    def test_unmetered_copies_do_not_scan_unrelated_files(self):
        sibling = self.folder / "Not a bundle.fission"
        sibling.symlink_to(self.source)
        self.create()
        with self.assertRaises(StorageError):
            storage(self.folder, 1)
        self.assertFalse(self.marker.exists())
        with self.assertRaises(ValueError):
            storage(self.machine, 1)

    def review(self, show):
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        choice = Choice("usage", "512", "2", "tcg", False, True, "saved")
        with open_machine(self.machine) as disk, patch("startup._display", side_effect=show):
            return review_folder([], self.root, self.machine, disk, plan, False, False, choice)

    def test_only_a_separate_folder_review_can_apply_a_limit(self):
        self.create()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        with open_machine(self.machine) as disk, patch("startup._display", return_value=b"limit 1\n"), \
                self.assertRaises(Refused):
            review_machine([], self.root, self.machine, disk, plan, False, False)
        for reply in (b"limit 01\n", b"limit -1\n", b"limit 1\nlimit 0\n", b"start 512 2 tcg 0 1 saved 8\n"):
            with self.assertRaises(Refused):
                self.review(lambda *args: reply)
        self.assertIsNone(self.review(lambda *args: b"cancel\n"))
        self.assertEqual(self.review(lambda *args: b"back\n"), "")
        self.assertEqual(storage(self.folder).limit_gib, 0)

        def apply(command, scratch, fields):
            self.assertEqual(len(fields), 24)
            self.assertEqual(fields[1:3], ("512", "2"))
            self.assertEqual(fields[17:23], ("Test ? lab", 1, 0, 512, 0, 0))
            return b"limit 3\n"

        self.assertIn("3 GiB", self.review(apply))
        self.assertEqual(storage(self.folder).limit_gib, 3)

    def test_no_lock_during_review_and_no_stale_update(self):
        self.create()

        def changed(*args):
            storage(self.folder, 5)
            return b"limit 2\n"

        with self.assertRaisesRegex(StorageError, "changed"):
            self.review(changed)
        self.assertEqual(storage(self.folder).limit_gib, 5)

        def added(*args):
            self.create(self.second)
            return b"limit 0\n"

        with self.assertRaisesRegex(StorageError, "changed"):
            self.review(added)
        self.assertEqual(storage(self.folder).limit_gib, 5)

    def test_moving_the_selected_bundle_during_review_changes_neither_folder(self):
        self.create()

        def moved(*args):
            self.machine.rename(self.root / self.machine.name)
            return b"limit 1\n"

        with self.assertRaisesRegex(StorageError, "moved"):
            self.review(moved)
        for path in (self.root, self.folder):
            self.assertFalse((path / ".fission-quota").exists())
