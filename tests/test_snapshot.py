# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise offline snapshots and atomic recovery without a guest."""

import fcntl
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from machine import (capacity_bytes, create_machine, create_snapshot, open_machine, open_snapshot,
                     restore_snapshot, verify_snapshot)
from media import open_media
from test_media import bios_disk, qcow_header


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.machine = self.base / "Source.fission"
        self.snapshot = self.base / "Before update.fission-snapshot"
        self.marker = self.snapshot / "snapshot.fission"
        self.disk = self.snapshot / "disk.img"
        self.restored = self.base / "Recovered.fission"

    def save(self, data=bios_disk()):
        source = self.base / "input"
        source.write_bytes(data)
        with open_media(source) as image, create_machine(self.machine, image, capacity_bytes(image)):
            pass
        source.unlink()

    def capture(self):
        with open_machine(self.machine) as source:
            return create_snapshot(self.snapshot, source)

    def test_private_portable_snapshot_restores_independent_locked_machine(self):
        self.save()
        digest = self.capture()
        self.assertEqual(digest, hashlib.sha256(bios_disk()).hexdigest())
        self.assertEqual(self.marker.read_bytes(), f"fission.snapshot.v1 raw 512 {digest}\n".encode("ascii"))
        self.assertEqual(set(self.snapshot.iterdir()), {self.marker, self.disk})
        for path, mode in ((self.snapshot, 0o700), (self.marker, 0o600), (self.disk, 0o600)):
            self.assertEqual(path.stat().st_mode & 0o777, mode)
        shutil.rmtree(self.machine)
        with open_snapshot(self.marker) as snapshot:
            self.assertEqual((snapshot.kind, snapshot.size, snapshot.digest), ("raw", 512, digest))
            self.assertEqual(fcntl.fcntl(snapshot.fd, fcntl.F_GETFL) & os.O_ACCMODE, os.O_RDONLY)
            self.assertFalse(os.get_inheritable(snapshot.fd))
            with self.assertRaisesRegex(ValueError, "already in use"), open_snapshot(self.snapshot):
                self.fail("Opened a busy snapshot")
            with restore_snapshot(self.restored, snapshot) as disk:
                self.assertTrue(disk.persistent)
                self.assertEqual(os.pread(disk.fd, 512, 0), bios_disk())
                os.pwrite(disk.fd, b"new", 0)
                with self.assertRaisesRegex(ValueError, "already in use"), open_machine(self.restored):
                    self.fail("Opened a second writer")
            verify_snapshot(snapshot)
        with self.assertRaises(OSError):
            os.fstat(snapshot.fd)
        self.assertEqual(self.disk.read_bytes(), bios_disk())
        with open_machine(self.restored) as disk:
            self.assertEqual(os.pread(disk.fd, 3, 0), b"new")

    def test_sparse_and_unbootable_raw_disks_keep_all_bytes(self):
        size = 4 * 1024 ** 2
        self.save(bios_disk() + bytes(size - 512))
        with open_machine(self.machine) as source:
            os.pwrite(source.fd, bytes(512), 0)
            os.pwrite(source.fd, b"end", size - 3)
        self.assertEqual(self.capture(), hashlib.sha256(bytes(size - 3) + b"end").hexdigest())
        with open_snapshot(self.snapshot) as snapshot, restore_snapshot(self.restored, snapshot) as disk:
            for fd in (snapshot.fd, disk.fd):
                self.assertLess(os.fstat(fd).st_blocks * 512, size)
                self.assertEqual(os.pread(fd, 512, 0), bytes(512))
                self.assertEqual(os.pread(fd, 3, size - 3), b"end")

    def test_qcow2_copies_file_length_and_preserves_virtual_capacity(self):
        data = qcow_header()
        self.save(data)
        self.assertEqual(self.capture(), hashlib.sha256(data).hexdigest())
        with open_snapshot(self.snapshot) as snapshot, restore_snapshot(self.restored, snapshot) as disk:
            self.assertEqual((snapshot.kind, disk.kind), ("qcow2", "qcow2"))
            self.assertEqual((snapshot.size, disk.size), (1 << 24, 1 << 24))
            self.assertEqual(os.fstat(disk.fd).st_size, len(data))
            self.assertEqual(os.pread(disk.fd, len(data), 0), data)

    def test_source_and_destination_types_are_distinct(self):
        self.save()
        source = self.base / "temporary.img"
        source.write_bytes(bios_disk())
        with open_media(source) as image, self.assertRaises(ValueError):
            create_snapshot(self.snapshot, image)
        with open_machine(self.machine) as saved, self.assertRaises(ValueError):
            create_snapshot(self.restored, saved)
        self.capture()
        with open_snapshot(self.snapshot) as snapshot:
            with self.assertRaises(ValueError), create_machine(self.restored, snapshot, snapshot.size):
                self.fail("Bypassed restore verification")
            with self.assertRaises(ValueError), restore_snapshot(self.base / "bad.fission-snapshot", snapshot):
                self.fail("Restored as a snapshot")

    def test_machine_and_snapshot_destinations_cannot_nest(self):
        self.save()
        self.capture()
        original = self.base / "original.img"
        original.write_bytes(bios_disk())
        for parent in (self.snapshot, self.machine):
            subdir = parent / "more"
            subdir.mkdir()
            with open_machine(self.machine) as source, self.assertRaisesRegex(ValueError, "outside"):
                create_snapshot(parent / "Nested.fission-snapshot", source)
            with open_snapshot(self.snapshot) as snap, self.assertRaisesRegex(ValueError, "outside"), \
                    restore_snapshot(subdir / "Nested.fission", snap):
                self.fail("Restored inside an existing bundle")
            with open_media(original) as source, self.assertRaisesRegex(ValueError, "outside"), \
                    create_machine(parent / "Nested.fission", source, source.size):
                self.fail("Created a nested machine")
            self.assertEqual(list(subdir.iterdir()), [])

    def test_malformed_or_aliased_components_are_refused(self):
        self.save()
        digest = self.capture().encode("ascii")
        valid = self.marker.read_bytes()
        for data in (valid + b"\n", valid + b"target=elsewhere", valid.replace(b"v1", b"v2"),
                     valid.replace(b"512", b"0512", 1), valid.replace(b"512", b"1024", 1),
                     valid.replace(b"raw", b"../disk.img"), valid.replace(digest, digest.upper()),
                     valid.replace(digest, digest[:-1])):
            self.marker.write_bytes(data)
            with self.subTest(data=data), self.assertRaises(ValueError), open_snapshot(self.marker):
                self.fail("Accepted a malformed snapshot")
        self.marker.write_bytes(valid)
        alias = self.base / "alias.fission-snapshot"
        alias.symlink_to(self.snapshot)
        with self.assertRaises(OSError), open_snapshot(alias / self.marker.name):
            self.fail("Followed a link to a directory")
        alias.unlink()
        for path in (self.disk, self.marker):
            path.chmod(0o644)
            with self.assertRaises(ValueError), open_snapshot(self.snapshot):
                self.fail("Opened a public file")
            path.chmod(0o600)
            os.link(path, alias)
            with self.assertRaises(ValueError), open_snapshot(self.snapshot):
                self.fail("Opened a hard link")
            alias.unlink()
            path.rename(alias)
            path.symlink_to(alias)
            with self.assertRaises(ValueError), open_snapshot(self.snapshot):
                self.fail("Followed a symlink")
            path.unlink()
            alias.rename(path)

    def test_review_pins_the_disk_and_detects_changes_during_verification(self):
        self.save()
        self.capture()
        with open_snapshot(self.marker) as snapshot:
            pinned = self.snapshot / "moved"
            self.disk.rename(pinned)
            self.disk.write_bytes(bytes(512))
            with restore_snapshot(self.restored, snapshot) as disk:
                self.assertEqual(os.pread(disk.fd, 512, 0), bios_disk())
            read = os.pread

            def change(*args):
                data = read(*args)
                with pinned.open("ab") as changed:
                    changed.write(b"extra")
                return data

            with patch("machine.os.pread", side_effect=change), self.assertRaisesRegex(ValueError, "changed"):
                verify_snapshot(snapshot)

    def test_picker_cannot_mistake_a_snapshot_disk_for_an_unchecked_image(self):
        self.save()
        self.capture()
        with self.assertRaisesRegex(ValueError, "snapshot.fission"), open_media(self.disk):
            self.fail("Opened the snapshot disk directly")

    def test_capture_compares_the_staged_bytes_with_the_source(self):
        self.save()
        write = os.pwrite
        with patch("machine.os.pwrite", side_effect=lambda fd, data, pos: write(fd, bytes(len(data)), pos)), \
                self.assertRaisesRegex(ValueError, "checksum"):
            self.capture()
        self.assertFalse(self.snapshot.exists())
        self.assertEqual(list(self.base.iterdir()), [self.machine])

    def test_damage_and_bad_restored_bytes_prevent_publication(self):
        self.save()
        self.capture()
        write = os.pwrite
        with open_snapshot(self.snapshot) as snapshot:
            verify_snapshot(snapshot)
            with patch("machine.os.pwrite", side_effect=lambda fd, data, pos: write(fd, bytes(len(data)), pos)), \
                    self.assertRaisesRegex(ValueError, "checksum"), restore_snapshot(self.restored, snapshot):
                self.fail("Published a corrupted copy")
            self.disk.write_bytes(bytes(512))
            with self.assertRaisesRegex(ValueError, "checksum"):
                verify_snapshot(snapshot)
            with self.assertRaisesRegex(ValueError, "checksum"), restore_snapshot(self.restored, snapshot):
                self.fail("Restored a corrupt snapshot")
        self.assertEqual(set(self.base.iterdir()), {self.machine, self.snapshot})

    def test_failures_clean_up_staging_and_never_replace_a_destination(self):
        self.save()
        for operation in ("machine.os.pwrite", "machine._digest", "machine._publish"):
            with patch(operation, side_effect=OSError("disk failure")), self.assertRaises(OSError):
                self.capture()
            self.assertEqual(list(self.base.iterdir()), [self.machine])
        self.capture()
        with self.assertRaises(FileExistsError):
            self.capture()
        with open_snapshot(self.snapshot) as snapshot:
            with self.assertRaises(FileExistsError), restore_snapshot(self.machine, snapshot):
                self.fail("Replaced a machine")
            with patch("machine.os.fsync", side_effect=OSError("no space")), \
                    self.assertRaises(OSError), restore_snapshot(self.restored, snapshot):
                self.fail("Published a partial restore")
            verify_snapshot(snapshot)
        self.assertEqual(set(self.base.iterdir()), {self.machine, self.snapshot})


if __name__ == "__main__":
    unittest.main()
