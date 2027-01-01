# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""The machine library selects a reviewed object, never a display name."""

from dataclasses import replace
import fcntl
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from archives import ArchiveSelection, create_archive, verify_archive
from library import open_library
from machine import (Machine, Snapshot, capacity_bytes, create_machine, create_snapshot,
                     open_machine, open_snapshot)
from media import check_source, open_media
from storage import storage
from test_media import bios_disk, change_payload, hybrid_disc, qcow_header


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder = self.base / "Local machines"
        self.folder.mkdir()
        self.machine = self.folder / "Lab.fission"
        self.disk = self.machine / "disk.img"
        self.marker = self.machine / "machine.fission"
        self.snapshot = self.folder / "Before.fission-snapshot"
        self.archive = self.folder / "after.FISSION-ARCHIVE"

    def save(self, path=None, data=None):
        source = self.base / "disk.raw"
        source.write_bytes(bios_disk() if data is None else data)
        with open_media(source) as image, create_machine(path or self.machine, image, capacity_bytes(image)):
            pass

    def copies(self):
        self.save()
        with open_machine(self.machine) as machine:
            create_snapshot(self.snapshot, machine)
        create_archive(self.snapshot, self.archive)

    def test_order_types_and_free_space_without_recursion_or_verification(self):
        self.copies()
        other = self.folder / "lab.fission"
        self.save(other, qcow_header())
        (self.folder / "Notes").mkdir()
        self.save(self.folder / "Notes/Hidden.fission")
        (self.folder / "image.img").write_bytes(bios_disk())
        with open_library(self.folder) as library:
            self.assertGreater(library.available_bytes, 0)
            with patch("archives._expand", side_effect=AssertionError("Expanded while listing")):
                rows = library.scan()
            self.assertIsInstance(rows, tuple)
            self.assertEqual([r.name for r in rows], [self.archive.name, self.snapshot.name,
                                                       self.machine.name, other.name])
            self.assertEqual([r.category for r in rows], ["archive", "snapshot", "machine", "machine"])
            self.assertEqual([r.kind for r in rows], ["raw", "raw", "raw", "qcow2"])
            self.assertEqual([r.capacity for r in rows], [512, 512, 512, 1 << 24])
            for row, expected in zip(rows, (ArchiveSelection, Snapshot, Machine, Machine)):
                self.assertEqual(row.state, "ready")
                with library.open(row) as media:
                    self.assertIsInstance(media, expected)
                    self.assertFalse(os.get_inheritable(media.fd))
                    if expected is ArchiveSelection:
                        verify_archive(media)
                    else:
                        with self.assertRaisesRegex(ValueError, "in use"), library.open(row):
                            self.fail("Setup did not retain the bundle lock")

    def test_iso_rows_show_the_image_length_and_open_read_only_outside_the_quota(self):
        disc = self.folder / "Boot.ISO"
        disc.write_bytes(hybrid_disc())
        disc.chmod(0o400)
        (self.folder / "unrelated.iso.part").touch()
        self.save()
        with open_library(self.folder) as library:
            row, machine = library.scan()
            self.assertEqual((row.category, row.kind, row.capacity, row.state, row.boot_modes),
                             ("iso", "iso", disc.stat().st_size, "ready", ("bios",)))
            self.assertEqual(machine.boot_modes, ())
            with library.open(row) as medium:
                self.assertFalse(medium.persistent)
                self.assertEqual(fcntl.fcntl(medium.fd, fcntl.F_GETFL) & os.O_ACCMODE, os.O_RDONLY)
                self.assertTrue(os.path.samestat(check_source(medium), disc.stat()))
                self.assertFalse(os.get_inheritable(medium.fd))
            self.assertTrue(medium.owner.closed)
        self.assertEqual(storage(self.folder, 1).used, 512)

    def test_damaged_discs_links_and_misnamed_disks_cannot_be_selected(self):
        (self.folder / "Hard disk.iso").write_bytes(bios_disk())
        (self.folder / "Standalone.iso").write_bytes(qcow_header())
        (self.folder / "Incomplete.iso").write_bytes(hybrid_disc()[:18 * 2048])
        (self.folder / "Folder.iso").mkdir()
        os.mkfifo(self.folder / "Pipe.iso")
        external = self.base / "Good.iso"
        external.write_bytes(hybrid_disc())
        (self.folder / "Link.ISO").symlink_to(external)
        with open_library(self.folder) as library, patch("media._check_qcow2", side_effect=AssertionError):
            rows = library.scan()
            self.assertEqual(len(rows), 6)
            for row in rows:
                self.assertEqual((row.category, row.state, row.capacity, row.kind, row.boot_modes),
                                 ("iso", "unavailable", 0, "", ()))
                with self.assertRaises(ValueError), library.open(row):
                    self.fail("Opened an unavailable disc")

    def test_an_iso_replacement_or_in_place_edit_requires_a_fresh_review(self):
        disc = self.folder / "Setup.iso"
        disc.write_bytes(hybrid_disc(efi=True))
        with open_library(self.folder) as library:
            first, = library.scan()
            self.assertEqual(first.boot_modes, ("uefi",))
            other = self.base / "Copy.iso"
            shutil.copy2(disc, other)
            other.replace(disc)
            with self.assertRaisesRegex(ValueError, "changed"), library.open(first):
                self.fail("Opened a different ISO")
            second, = library.scan()
            change_payload(disc)
            with self.assertRaisesRegex(ValueError, "changed"), library.open(second):
                self.fail("Opened edited disc data")
            third, = library.scan()
            with library.open(third) as medium:
                disc.rename(self.base / "Moved.iso")
                disc.write_bytes(hybrid_disc())
                self.assertFalse(os.path.samestat(check_source(medium), disc.stat()))
                self.assertEqual(medium.boot_modes, ("uefi",))

    def test_attachment_scan_only_probes_discs_and_retires_the_previous_list(self):
        self.copies()
        disc = self.folder / "Rescue.iso"
        disc.write_bytes(hybrid_disc())
        with open_library(self.folder) as library:
            initial = library.scan()
            with patch("library._OPENERS", {}):
                item, = library.scan(isos_only=True)
            self.assertEqual(item.name, disc.name)
            for old in initial:
                with self.assertRaisesRegex(ValueError, "current library"), library.open(old):
                    self.fail("A pre-refresh item remained selectable")
            with library.open(item) as media:
                self.assertTrue(os.path.samestat(check_source(media), disc.stat()))

    def test_the_folder_bound_counts_iso_files_before_probing_them(self):
        for index in range(257):
            (self.folder / f"disc-{index}.iso").touch()
        with open_library(self.folder) as library, patch("library.open_media") as probe:
            with self.assertRaisesRegex(ValueError, "256"):
                library.scan()
            (self.folder / "disc-0.iso").rename(self.folder / "Extra.fission")
            with self.assertRaisesRegex(ValueError, "256"):
                library.scan(isos_only=True)
            probe.assert_not_called()

    def test_busy_rows_release_locks_and_need_a_refresh(self):
        self.copies()
        with open_library(self.folder) as library:
            with open_machine(self.machine), open_snapshot(self.snapshot), self.archive.open("rb") as file:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                rows = library.scan()
                self.assertEqual([r.state for r in rows], ["busy"] * 3)
            for row in rows:
                with self.assertRaises(ValueError), library.open(row):
                    self.fail("A busy item was opened without refreshing")
            ready = library.scan()
            self.assertEqual([r.state for r in ready], ["ready"] * 3)
            with open_machine(self.machine), open_snapshot(self.snapshot), self.archive.open("rb") as file:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaisesRegex(ValueError, "in use"), library.open(ready[-1]):
                    self.fail("Opened a machine locked after review")

    def test_broken_items_and_aliases_do_not_block_healthy_rows(self):
        self.save()
        (self.folder / "Alias.fission").symlink_to(self.machine)
        (self.folder / "bad.fission-snapshot").mkdir(mode=0o700)
        (self.folder / "bad.fission-archive").write_bytes(b"bad")
        os.mkfifo(self.archive)
        os.mkfifo(self.folder / "Pipe.fission")
        unsafe = self.folder / "Unsafe.fission"
        self.save(unsafe)
        (unsafe / "disk.img").unlink()
        os.mkfifo(unsafe / "disk.img")
        with open_library(self.folder) as library:
            rows = library.scan()
            self.assertEqual(len(rows), 7)
            for row in rows:
                if row.name == self.machine.name:
                    self.assertEqual(row.state, "ready")
                else:
                    self.assertEqual((row.state, row.capacity, row.kind), ("unavailable", 0, ""))
                    with self.assertRaises(ValueError), library.open(row):
                        self.fail("Opened an unavailable item")
        alias = self.base / "Alias"
        alias.symlink_to(self.folder)
        for path in (alias, self.machine):
            with self.assertRaises((OSError, ValueError)), open_library(path):
                self.fail("Accepted a linked or nested library")

    def test_stale_forged_and_cross_library_rows_refused(self):
        self.save()
        with open_library(self.folder) as library, open_library(self.folder) as second:
            first, = library.scan()
            next_row, = library.scan()
            other, = second.scan()
            for row in (first, other, replace(next_row), replace(next_row, name="../Other.fission"), 0):
                with self.assertRaises(ValueError), library.open(row):
                    self.fail("Unreviewed selection")
        with open_library(self.folder), self.assertRaisesRegex(ValueError, "closed"), library.open(next_row):
            self.fail("An expired library reused an open descriptor")

    def test_replaced_folder_rejects_relocated_original_item(self):
        self.save()
        with open_library(self.folder) as library:
            row, = library.scan()
            moved = self.folder.rename(self.base / "Old")
            self.folder.mkdir()
            (moved / self.machine.name).rename(self.machine)
            with self.assertRaisesRegex(ValueError, "folder changed"), library.open(row):
                self.fail("Followed a moved library")
            with self.assertRaises(ValueError):
                library.scan()

    def test_replaced_bundle_marker_disk_or_archive_with_identical_bytes(self):
        self.copies()
        with open_library(self.folder) as library:
            for target in (self.marker, self.disk, self.snapshot / "snapshot.fission", self.archive, self.machine):
                with self.subTest(target=target):
                    name = target.name if target.parent == self.folder else target.parent.name
                    row = next(r for r in library.scan() if r.name == name)
                    other = self.base / "New"
                    if target.is_dir():
                        shutil.copytree(target, other)
                        target.rename(self.base / "Previous")
                    else:
                        shutil.copy2(target, other)
                    other.rename(target)
                    with self.assertRaisesRegex(ValueError, "changed"), library.open(row):
                        self.fail("Accepted a different object")

    def test_in_place_disk_edit_and_snapshot_digest_change_refused(self):
        self.copies()
        with open_library(self.folder) as library:
            for target in (self.disk, self.snapshot / "disk.img", self.archive):
                name = target.name if target.parent == self.folder else target.parent.name
                row = next(r for r in library.scan() if r.name == name)
                with target.open("r+b") as file:
                    file.seek(-1, os.SEEK_END)
                    byte, = file.read(1)
                    file.seek(-1, os.SEEK_END)
                    file.write(bytes([byte ^ 1]))
                with self.assertRaisesRegex(ValueError, "changed"), library.open(row):
                    self.fail("Opened edited data")
            row = next(r for r in library.scan() if r.category == "snapshot")
            marker = self.snapshot / "snapshot.fission"
            marker.write_text("fission.snapshot.v1 raw 512 " + "1" * 64 + "\n")
            with self.assertRaisesRegex(ValueError, "changed"), library.open(row):
                self.fail("Opened a snapshot with a different recorded checksum")

    def test_empty_folder_and_limit_count_only_recognized_names(self):
        with open_library(self.folder) as library:
            self.assertEqual(library.scan(), ())
            self.save()
            (self.folder / "unrelated.txt").touch()
            for i in range(255):
                (self.folder / f"{i}.fission-archive").touch()
            rows = library.scan()
            self.assertEqual(len(rows), 256)
            (self.folder / "one more.fission").touch()
            with self.assertRaisesRegex(ValueError, "256"):
                library.scan()
            with self.assertRaises(ValueError), library.open(rows[-1]):
                self.fail("Failed rescan left a stale selection")
