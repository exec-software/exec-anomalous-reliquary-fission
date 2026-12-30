# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""A stopped installer can hand its locked disk back to setup exactly as it was left."""

from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from machine import (after_install, backup_variables, capacity_bytes, check_machine_path, check_variables,
                     create_machine, default_firmware, open_machine, saved_variables)
from media import open_media
from test_media import bios_disk, change_payload, qcow_header


TEMPLATE = bytes(4096)


class MachineReviewTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.held = ExitStack()
        self.addCleanup(self.held.close)
        self.folder = Path(scratch.name)
        self.target = self.folder / "Installed.fission"
        self.variables = self.target / "uefi-vars.fd"

    def create(self, data=None):
        source = self.folder / "source.img"
        source.write_bytes(bios_disk() if data is None else data)
        with open_media(source) as image:
            return self.held.enter_context(create_machine(self.target, image, capacity_bytes(image)))

    def test_bios_keeps_writes_and_both_locks(self):
        machine = self.create()
        os.pwrite(machine.fd, b"guest", 0)
        reviewed = after_install(machine, None)
        self.assertIs(reviewed, machine)
        self.assertEqual(os.pread(reviewed.fd, 5, 0), b"guest")
        with self.assertRaisesRegex(ValueError, "in use"), open_machine(self.target):
            self.fail("The directory was unlocked during review")
        with (self.target / "disk.img").open("rb") as other, self.assertRaises(BlockingIOError):
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertFalse(self.variables.exists())

    def test_first_and_later_uefi_writes_are_ready_for_setup_and_backup(self):
        machine = self.create(qcow_header())
        for first in (True, False):
            with self.subTest(first=first), saved_variables(machine, TEMPLATE) as store:
                store.prepare_start()
                store.keep = True
                change_payload(self.variables)
                review = after_install(machine, store)
                self.assertEqual((review.fd, review.directory), (machine.fd, machine.directory))
                self.assertNotEqual(review.variables, machine.variables)
                self.assertEqual(default_firmware(review, review.boot_modes), "uefi")
                check_variables(review, len(TEMPLATE))
            self.assertEqual(backup_variables(review), self.variables.read_bytes())
            machine = review
        self.assertIs(after_install(machine, None), machine)
        change_payload(self.variables)
        with self.assertRaisesRegex(ValueError, "changed"):
            after_install(machine, None)

    def test_replaced_disk_with_identical_geometry_is_refused(self):
        machine = self.create()
        disk = self.target / "disk.img"
        disk.rename(self.target / "original")
        disk.write_bytes(bios_disk())
        disk.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "replaced"):
            after_install(machine, None)

    def test_review_accepts_directory_or_marker_even_when_both_use_the_same_name(self):
        self.target = self.folder / "machine.fission"
        machine = self.create()
        marker = self.target / "machine.fission"
        check_machine_path(machine, self.target)
        check_machine_path(machine, marker)
        moved = self.folder / "Moved.fission"
        self.target.rename(moved)
        self.target.mkdir(mode=0o700)
        marker.write_bytes((moved / marker.name).read_bytes())
        marker.chmod(0o600)
        for path in (self.target, marker):
            with self.assertRaisesRegex(ValueError, "moved or replaced"):
                check_machine_path(machine, path)
        marker.unlink()
        self.target.rmdir()
        self.target.symlink_to(moved)
        with self.assertRaises((OSError, ValueError)):
            check_machine_path(machine, marker)

    def test_changed_descriptor_and_damaged_qcow2_are_refused(self):
        machine = self.create(qcow_header())
        marker = self.target / "machine.fission"
        original = marker.read_bytes()
        marker.write_bytes(b"fission.machine.v1 raw 512\n")
        with self.assertRaisesRegex(ValueError, "descriptor"):
            after_install(machine, None)
        marker.write_bytes(original)
        os.pwrite(machine.fd, b"broken", 0)
        with self.assertRaisesRegex(ValueError, "qcow2"):
            after_install(machine, None)

    def test_staged_uncommitted_or_replaced_flash_cannot_be_adopted(self):
        machine = self.create()
        with saved_variables(machine, TEMPLATE) as store:
            with self.assertRaises(ValueError):
                after_install(machine, store)
            store.prepare_start()
            with self.assertRaises(ValueError):
                after_install(machine, store)
            store.keep = True
            self.variables.rename(self.target / "original")
            self.variables.write_bytes(TEMPLATE)
            self.variables.chmod(0o600)
            with self.assertRaisesRegex(ValueError, "changed"):
                after_install(machine, store)
            with self.assertRaisesRegex(ValueError, "changed"):
                after_install(machine, None)

    def test_truncated_or_shared_settings_are_refused(self):
        machine = self.create()
        with saved_variables(machine, TEMPLATE) as store:
            store.prepare_start()
            store.keep = True
            os.ftruncate(store.fd, 1)
            with self.assertRaisesRegex(ValueError, "changed"):
                after_install(machine, store)
            os.ftruncate(store.fd, len(TEMPLATE))
            self.variables.chmod(0o640)
            with self.assertRaisesRegex(ValueError, "private"):
                after_install(machine, store)

    def test_flush_error_stops_review(self):
        machine = self.create()
        with saved_variables(machine, TEMPLATE) as store:
            store.prepare_start()
            store.keep = True
            for failed in (machine.fd, store.fd):
                def sync(fd):
                    if fd == failed:
                        raise OSError("Write failed")

                with self.subTest(fd=failed), patch("machine.os.fsync", side_effect=sync):
                    with self.assertRaisesRegex(OSError, "Write failed"):
                        after_install(machine, store)
