# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Test private disk creation, publication and reopening without a guest."""

import errno
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from machine import capacity_bytes, create_machine, open_machine
from media import MAX_DISK_BYTES, MediaChanged, open_media
from test_media import bios_disk, change_payload, hybrid_disc, qcow_header


GIB = 1024 ** 3


class MachineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "source.img"
        self.source.write_bytes(bios_disk() + bytes(512))
        self.machine = self.base / "Guest 1.fission"
        self.marker = self.machine / "machine.fission"
        self.disk = self.machine / "disk.img"

    def create(self):
        with open_media(self.source) as source, create_machine(self.machine, source, capacity_bytes(source)):
            pass

    def refused(self, path):
        with self.assertRaises((ValueError, OSError)), open_machine(path):
            self.fail("Opened invalid machine")

    def test_separate_private_disk_keeps_writes_and_lock_during_entire_session(self):
        original = self.source.read_bytes()
        with open_media(self.source) as source, create_machine(self.machine, source, 1024) as live:
            self.assertEqual((live.kind, live.size, live.persistent), ("raw", 1024, True))
            self.assertFalse(os.get_inheritable(live.fd))
            self.assertEqual(fcntl.fcntl(live.fd, fcntl.F_GETFL) & os.O_ACCMODE, os.O_RDWR)
            self.assertEqual(os.pread(live.fd, 1024, 0), original)
            self.assertNotEqual(os.fstat(live.fd).st_ino, os.fstat(source.fd).st_ino)
            self.assertEqual(self.machine.stat().st_mode & 0o777, 0o700)
            self.assertEqual(self.disk.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.marker.read_bytes(), b"fission.machine.v1 raw 1024\n")
            os.pwrite(live.fd, b"first", 512)
            for path in (self.machine, self.marker):
                with self.assertRaisesRegex(ValueError, "already in use"), open_machine(path):
                    self.fail("Opened a second writer")
        with self.assertRaises(OSError):
            os.fstat(live.fd)
        with open_machine(self.marker) as saved:
            self.assertEqual(os.pread(saved.fd, 5, 512), b"first")
            os.pwrite(saved.fd, b"second", 512)
            self.refused(self.machine)
        with open_machine(self.machine) as saved:
            self.assertEqual(os.pread(saved.fd, 6, 512), b"second")
        self.assertEqual(original, self.source.read_bytes())

    def test_blank_iso_destination_is_sparse_and_reopens_without_boot_signature(self):
        original = hybrid_disc()
        self.source.write_bytes(original)
        with open_media(self.source) as iso:
            self.assertEqual(capacity_bytes(iso), 0)
            with create_machine(self.machine, iso, MAX_DISK_BYTES) as live:
                self.assertEqual((live.kind, live.size), ("raw", 256 * GIB))
                self.assertEqual(os.pread(live.fd, 512, 0), bytes(512))
                self.assertLess(os.fstat(live.fd).st_blocks * 512, GIB)
                os.pwrite(live.fd, b"end", live.size - 3)
        with open_machine(self.marker) as saved:
            self.assertEqual(os.pread(saved.fd, 3, saved.size - 3), b"end")
        self.assertEqual(original, self.source.read_bytes())

    def test_capacity_limits_and_clone_geometry_checked_before_publication(self):
        for data, invalid in (
            (bios_disk(), (0, 511, 513, 1024, GIB, True, 512.0)),
            (hybrid_disc(), (512, GIB - 512, GIB + 512, MAX_DISK_BYTES + GIB)),
            (qcow_header(), (512, 1 << 20, 1 << 25)),
        ):
            self.source.write_bytes(data)
            with open_media(self.source) as source:
                for capacity in invalid:
                    with self.subTest(kind=source.kind, size=capacity), self.assertRaises(ValueError), \
                            create_machine(self.machine, source, capacity):
                        self.fail("Created a machine with invalid geometry")
            self.assertEqual(list(self.base.iterdir()), [self.source])

    def test_private_qcow2_revalidates_geometry_and_external_references(self):
        original = qcow_header()
        self.source.write_bytes(original)
        self.create()
        disk = self.machine / "disk.qcow2"
        self.assertEqual(disk.read_bytes(), original)
        with open_machine(self.machine) as saved:
            self.assertEqual((saved.kind, saved.size), ("qcow2", 1 << 24))
        for offset in (0, 15, 31, 79):
            changed = bytearray(original)
            changed[offset] ^= 1
            disk.write_bytes(changed)
            self.refused(self.marker)
        self.assertEqual(self.source.read_bytes(), original)

    @unittest.skipUnless(shutil.which("qemu-img"), "qemu-img is needed to check a real qcow2")
    def test_real_qcow2_length_differs_from_its_capacity(self):
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", self.source, "8M"], check=True)
        self.create()
        self.source.unlink()
        with open_machine(self.marker) as disk:
            self.assertEqual(disk.size, 8 * 1024**2)
            self.assertLess(os.fstat(disk.fd).st_size, disk.size)
        subprocess.run(["qemu-img", "check", "-q", "-f", "qcow2", self.machine / "disk.qcow2"], check=True)

    def test_descriptor_has_no_path_or_permission_fields(self):
        self.create()
        valid = self.marker.read_bytes()
        for data in (b"", valid + b"\0", valid * 100, valid.replace(b"v1", b"v2"),
                     valid.replace(b"1024", b"01024"), valid.replace(b"1024", b"512"),
                     valid.replace(b"raw", b"../disk.img"), valid + b"approved\n"):
            with self.subTest(data=data[:64]):
                self.marker.write_bytes(data)
                self.refused(self.machine)
        self.marker.write_bytes(valid)
        self.disk.write_bytes(bios_disk())
        self.refused(self.machine)

    def test_owner_only_files_and_no_aliases_or_devices(self):
        self.create()
        for path in (self.machine, self.disk, self.marker):
            mode = path.stat().st_mode & 0o777
            path.chmod(mode | 0o010)
            self.refused(self.machine)
            path.chmod(mode)
        alias = self.base / "alias.fission"
        alias.symlink_to(self.machine)
        self.refused(alias)
        self.refused(alias / self.marker.name)
        alias.unlink()
        for path in (self.disk, self.marker):
            os.link(path, alias)
            self.refused(self.marker)
            alias.unlink()
            path.rename(alias)
            path.symlink_to(alias)
            self.refused(self.marker)
            path.unlink()
            os.mkfifo(path, 0o600)
            self.refused(self.marker)
            path.unlink()
            alias.rename(path)
        self.refused(self.disk)

    def test_sparse_copy_survives_without_extent_lookups(self):
        with self.source.open("r+b") as disk:
            disk.seek(3 * 1024 ** 2)
            disk.write(b"x" * 512)
        with patch("machine.os.lseek", side_effect=OSError(errno.EINVAL, "No extents")):
            self.create()
        self.assertEqual(self.disk.read_bytes(), self.source.read_bytes())
        self.assertLess(self.disk.stat().st_blocks * 512, self.disk.stat().st_size)

    def test_no_overwrite_even_if_destination_appears_mid_copy(self):
        import machine
        publish = machine._publish

        def race(*args):
            self.machine.mkdir()
            publish(*args)

        with patch("machine._publish", side_effect=race), self.assertRaises(FileExistsError):
            self.create()
        self.assertEqual(list(self.machine.iterdir()), [])
        self.assertEqual(set(self.base.iterdir()), {self.machine, self.source})
        with self.assertRaises(FileExistsError):
            self.create()
        self.machine.rmdir()
        self.machine.symlink_to(self.base / "absent")
        with self.assertRaises(FileExistsError):
            self.create()
        self.assertTrue(self.machine.is_symlink())

    def test_prepublication_failure_cleans_staging_but_session_failure_keeps_machine(self):
        for call in ("machine.os.fsync", "machine.os.pwrite", "machine._publish"):
            with self.subTest(call=call), patch(call, side_effect=OSError("write failed")), \
                    self.assertRaises(OSError):
                self.create()
            self.assertEqual(list(self.base.iterdir()), [self.source])
        with self.assertRaisesRegex(RuntimeError, "boot failed"), open_media(self.source) as source, \
                create_machine(self.machine, source, 1024):
            raise RuntimeError("boot failed")
        with open_machine(self.machine) as disk:
            self.assertEqual(os.pread(disk.fd, 512, 0), bios_disk())

    def test_changed_sources_never_publish_a_disk_or_blank_install_target(self):
        for data, capacity in ((bios_disk() + bytes(512), 1024), (hybrid_disc(), GIB), (qcow_header(), 1 << 24)):
            for when in ("review", "initialization"):
                self.source.write_bytes(data)
                with self.subTest(size=len(data), when=when), open_media(self.source) as source:
                    if when == "review":
                        change_payload(self.source)
                    initialize = Mock(side_effect=lambda _: change_payload(self.source))
                    with self.assertRaises(MediaChanged), create_machine(
                            self.machine, source, capacity, initialize=initialize):
                        self.fail("changed source published a machine")
                    self.assertEqual(initialize.call_count, int(when == "initialization"))
                    self.assertEqual(list(self.base.iterdir()), [self.source])

    def test_source_change_during_copy_aborts_creation(self):
        write = os.pwrite

        def changed(*args):
            with self.source.open("ab") as source:
                source.write(bytes(512))
            return write(*args)

        with patch("machine.os.pwrite", side_effect=changed), self.assertRaises(MediaChanged):
            self.create()
        self.assertEqual(list(self.base.iterdir()), [self.source])


if __name__ == "__main__":
    unittest.main()
