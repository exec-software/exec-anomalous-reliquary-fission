# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise saved firmware through private machine directories without QEMU."""

import fcntl
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from archives import create_archive, read_archive
from library import open_library
from machine import (check_variables, create_machine, create_snapshot, default_firmware,
                     open_machine, open_snapshot, restore_snapshot, saved_variables)
from media import open_media
from test_media import bios_disk, change_payload


TEMPLATE = b"f" * 4096


class SavedVariablesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.machine = self.base / "Lab.fission"
        self.variables = self.machine / "uefi-vars.fd"
        self.source = self.base / "original.raw"
        self.source.write_bytes(bios_disk())
        with open_media(self.source) as source, create_machine(self.machine, source, source.size):
            pass
        self.original = set(self.machine.iterdir())

    def install(self, path=None):
        file = path or self.variables
        file.write_bytes(TEMPLATE)
        file.chmod(0o600)

    def test_first_start_then_reopen_keeps_the_same_private_locked_file(self):
        with open_machine(self.machine) as guest:
            self.assertEqual(default_firmware(guest, guest.boot_modes), "bios")
            check_variables(guest, len(TEMPLATE))
            self.assertEqual(set(self.machine.iterdir()), self.original)
            with saved_variables(guest, TEMPLATE) as store:
                self.assertFalse(self.variables.exists())
                self.assertFalse(os.get_inheritable(store.fd))
                self.assertEqual(os.pread(store.fd, len(TEMPLATE), 0), TEMPLATE)
                store.prepare_start()
                info = self.variables.stat()
                self.assertTrue(os.path.samestat(os.fstat(store.fd), info))
                self.assertEqual((stat.S_IMODE(info.st_mode), info.st_nlink), (0o600, 1))
                with self.variables.open("rb") as other, self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                store.keep = True
                os.pwrite(store.fd, b"saved", 0)
            with self.assertRaises(OSError):
                os.fstat(store.fd)
        with open_machine(self.machine) as guest:
            self.assertEqual(default_firmware(guest, guest.boot_modes), "uefi")
            self.assertEqual(default_firmware(guest, ("bios",)), "bios")
            with saved_variables(guest, b"x" * len(TEMPLATE)) as store:
                store.prepare_start()
                self.assertTrue(os.path.samestat(os.fstat(store.fd), info))
                self.assertEqual(os.pread(store.fd, 5, 0), b"saved")
        self.assertEqual(self.variables.read_bytes(), b"saved" + TEMPLATE[5:])

    def test_unused_setup_and_refused_first_start_leave_no_store(self):
        for prepared in (False, True):
            with self.subTest(prepared=prepared), open_machine(self.machine) as guest:
                with saved_variables(guest, TEMPLATE) as store:
                    if prepared:
                        store.prepare_start()
                        self.assertTrue(self.variables.exists())
                self.assertEqual(set(self.machine.iterdir()), self.original)

    def test_incomplete_template_write_leaves_no_staging_file(self):
        with open_machine(self.machine) as guest, patch("machine.os.write", return_value=1):
            with self.assertRaises(OSError), saved_variables(guest, TEMPLATE):
                self.fail("A partial template became a writable guest device.")
        self.assertEqual(set(self.machine.iterdir()), self.original)

    def test_non_machine_and_locked_store_are_refused(self):
        with open_media(self.source) as source, self.assertRaises(ValueError), saved_variables(source, TEMPLATE):
            self.fail("A temporary image opened saved firmware.")
        self.install()
        with self.variables.open("rb") as held, open_machine(self.machine) as guest:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, "in use"), saved_variables(guest, TEMPLATE):
                self.fail("Opened a busy firmware store.")

    def test_wrong_mode_length_links_and_special_files_are_refused(self):
        other = self.base / "Other"
        self.install(other)
        for kind in ("shared", "short", "long", "symlink", "hardlink", "pipe"):
            with self.subTest(kind=kind):
                if kind == "symlink":
                    self.variables.symlink_to(other)
                elif kind == "hardlink":
                    self.variables.hardlink_to(other)
                elif kind == "pipe":
                    os.mkfifo(self.variables, 0o600)
                else:
                    self.install()
                    if kind == "shared":
                        self.variables.chmod(0o640)
                    else:
                        os.truncate(self.variables, len(TEMPLATE) + (1 if kind == "long" else -1))
                with open_machine(self.machine) as guest:
                    with self.assertRaises(ValueError):
                        check_variables(guest, len(TEMPLATE))
                    with self.assertRaises(ValueError), saved_variables(guest, TEMPLATE):
                        self.fail("Opened unsuitable firmware storage.")
                self.variables.unlink()
                self.assertEqual(other.read_bytes(), TEMPLATE)

    def test_changed_between_selection_and_setup(self):
        with open_machine(self.machine) as guest:
            self.install()
            with self.assertRaisesRegex(ValueError, "changed"), saved_variables(guest, TEMPLATE):
                self.fail("Unexpected settings appeared after selection.")
        with open_machine(self.machine) as guest:
            change_payload(self.variables)
            with self.assertRaisesRegex(ValueError, "changed"), saved_variables(guest, TEMPLATE):
                self.fail("An in-place edit survived review.")

    def test_changed_or_replaced_while_waiting_for_start(self):
        for replace in (False, True):
            self.install()
            with self.subTest(replace=replace), open_machine(self.machine) as guest:
                with saved_variables(guest, TEMPLATE) as store:
                    if replace:
                        other = self.base / "Replacement"
                        self.install(other)
                        other.replace(self.variables)
                    else:
                        change_payload(self.variables)
                    expected = self.variables.read_bytes()
                    with self.assertRaises(ValueError):
                        store.prepare_start()
                self.assertEqual(self.variables.read_bytes(), expected)

    def test_publish_never_replaces_a_newcomer_or_removes_it_on_refusal(self):
        for published in (False, True):
            with self.subTest(published=published), open_machine(self.machine) as guest:
                with saved_variables(guest, TEMPLATE) as store:
                    if published:
                        store.prepare_start()
                    other = self.base / "Other"
                    self.install(other)
                    identity = other.stat()
                    other.replace(self.variables)
                    if not published:
                        with self.assertRaises(FileExistsError):
                            store.prepare_start()
                self.assertTrue(os.path.samestat(identity, self.variables.stat()))
                self.variables.unlink()
                self.assertEqual(set(self.machine.iterdir()), self.original)

    def test_in_place_firmware_edit_invalidates_a_library_row(self):
        self.install()
        with open_library(self.base) as library:
            row, = library.scan()
            change_payload(self.variables)
            with self.assertRaisesRegex(ValueError, "changed"), library.open(row):
                self.fail("The row represented older firmware settings.")
            refreshed, = library.scan()
            with library.open(refreshed) as guest:
                self.assertEqual(default_firmware(guest, guest.boot_modes), "uefi")

    def test_snapshot_and_archive_restore_only_the_disk(self):
        self.install()
        snapshot = self.base / "Before.fission-snapshot"
        archive = self.base / "Before.fission-archive"
        restored = self.base / "Recovered.fission"
        unpacked = self.base / "Unpacked.fission"
        with open_machine(self.machine) as guest:
            create_snapshot(snapshot, guest)
        self.assertFalse((snapshot / self.variables.name).exists())
        with open_snapshot(snapshot) as copy, restore_snapshot(restored, copy):
            pass
        create_archive(self.machine, archive)
        read_archive(archive, destination=unpacked)
        for path in (restored, unpacked):
            with open_machine(path) as guest:
                self.assertIsNone(guest.variables)
                self.assertEqual(default_firmware(guest, guest.boot_modes), "bios")
                self.assertEqual((path / "disk.img").read_bytes(), bios_disk())
        self.assertEqual(self.variables.read_bytes(), TEMPLATE)
