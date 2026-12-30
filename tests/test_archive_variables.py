# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Portable archives must preserve the checked disk and UEFI store together."""

import hashlib
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import archives
from archives import create_archive, export_archive, open_archive, read_archive, restore_archive, verify_archive
from machine import capacity_bytes, create_machine, create_snapshot, default_firmware, open_machine
from media import open_media
from test_archive import sealed
from test_archive_selection import output_mode
from test_media import bios_disk, change_payload, qcow_header


class ArchiveVariablesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.machine = self.root / "Original.fission"
        self.snapshot = self.root / "Copy.fission-snapshot"
        self.archive = self.root / "Backup.fission-archive"
        self.recovered = self.root / "Restored.fission"
        self.variables = self.machine / "uefi-vars.fd"

    def save(self, data, variables):
        image = self.root / "Input"
        image.write_bytes(data)
        with open_media(image) as source, create_machine(self.machine, source, capacity_bytes(source)):
            pass
        image.unlink()
        self.variables.write_bytes(variables)
        self.variables.chmod(0o600)

    def test_single_stream_crosses_disk_boundary_and_recovers_independent_settings(self):
        data = bios_disk() + bytes(2 * 1024**2)
        # Span multiple inflater blocks. Give change_payload a known final byte.
        variables = os.urandom(1024**2 + 4096 - 1) + b"v"
        self.save(data, variables)
        (self.machine / "unrelated").write_bytes(b"Host-only data")
        info = create_archive(self.machine, self.archive)
        disk_sha = hashlib.sha256(data).hexdigest()
        vars_sha = hashlib.sha256(variables).hexdigest()
        header = f"fission.archive.v2 raw {len(data)} {len(data)} {disk_sha} {len(variables)} {vars_sha}\n".encode()
        contents = self.archive.read_bytes()
        self.assertEqual(contents[:len(header)], header)
        self.assertEqual(contents, sealed(contents[:-32]))
        decoder = zlib.decompressobj()
        self.assertEqual(decoder.decompress(contents[len(header):-32]), data + variables)
        self.assertTrue(decoder.eof)
        self.assertFalse(decoder.unused_data)
        with open_archive(self.archive) as review:
            self.assertEqual(review.variables_size, len(variables))
            self.assertEqual(verify_archive(review), info)
            with restore_archive(self.recovered, review) as guest:
                self.assertEqual(default_firmware(guest, guest.boot_modes), "uefi")
                self.assertEqual(os.pread(guest.fd, guest.size + 1, 0), data)
                self.assertLess(os.fstat(guest.fd).st_blocks * 512, len(data))
                self.assertEqual({file.name for file in self.recovered.iterdir()},
                                 {"machine.fission", "disk.img", "uefi-vars.fd"})
                store = self.recovered / "uefi-vars.fd"
                self.assertEqual(stat.S_IMODE(store.stat().st_mode), 0o600)
                self.assertEqual(store.read_bytes(), variables)
                self.assertFalse(store.samefile(self.variables))
                change_payload(store)
                self.assertNotEqual(store.read_bytes(), variables)
        self.assertEqual(self.variables.read_bytes(), variables)
        self.assertEqual(self.archive.read_bytes(), contents)

    def test_qcow2_snapshot_export_checks_its_own_store(self):
        data = qcow_header()
        # Incompressible settings alone exceed the disk's compressed size allowance.
        variables = os.urandom(540672 - 1) + b"v"
        self.save(data, variables)
        with open_machine(self.machine) as disk:
            create_snapshot(self.snapshot, disk)
        change_payload(self.variables)
        info = create_archive(self.snapshot / "snapshot.fission", self.archive)
        self.assertEqual(info.length, len(data))
        self.assertEqual(info.variables_digest, hashlib.sha256(variables).hexdigest())
        self.assertEqual(read_archive(self.archive, destination=self.recovered), info)
        self.assertEqual((self.recovered / "uefi-vars.fd").read_bytes(), variables)
        self.assertEqual((self.recovered / "disk.qcow2").read_bytes(), data)
        self.archive.unlink()
        change_payload(self.snapshot / "uefi-vars.fd")
        with self.assertRaisesRegex(ValueError, "checksum"):
            create_archive(self.snapshot, self.archive)
        self.assertEqual(set(self.root.iterdir()), {self.machine, self.snapshot, self.recovered})

    def test_header_enforces_version_and_settings_bounds_before_inflation(self):
        disk = bios_disk()
        digest = hashlib.sha256(disk).hexdigest()
        settings = hashlib.sha256(bytes(4096)).hexdigest()
        line = f"fission.archive.v2 raw 512 512 {digest} 4096 {settings}\n".encode()
        body = zlib.compress(disk + bytes(4096))
        for bad in (line.replace(b"v2", b"v1"), line.replace(b"v2", b"v3"),
                    line.replace(b"4096", b"0"), line.replace(b"4096", b"04096"),
                    line.replace(b"4096", b"4095"), line.replace(b"4096", b"2097152"),
                    line.replace(settings.encode(), b"X" * 64), line.split(b" 4096 ")[0] + b"\n"):
            with self.subTest(header=bad):
                self.archive.write_bytes(sealed(bad + body))
                with self.assertRaises(ValueError), open_archive(self.archive):
                    self.fail("Accepted invalid settings during review")

    def test_reject_damaged_contents_even_with_new_trailer(self):
        disk = bios_disk()
        variables = b"v" * 4096
        digest = hashlib.sha256(disk).hexdigest()
        settings = hashlib.sha256(variables).hexdigest()
        header = f"fission.archive.v2 raw 512 512 {digest} 4096 {settings}\n".encode()
        body = zlib.compress(disk + variables)
        for bad in (header + zlib.compress(disk + variables[:-1]),
                    header + zlib.compress(disk + variables + b"x"),
                    header + zlib.compress(disk) + zlib.compress(variables),
                    header + zlib.compress(disk + bytes(len(variables))),
                    header + zlib.compress(bytes(512) + variables),
                    header + body + zlib.compress(b""), header + body[:-1]):
            with self.subTest(header=bad.split(b"\n", 1)[0], length=len(bad)):
                self.archive.write_bytes(sealed(bad))
                for destination in (None, self.recovered):
                    with self.assertRaises(ValueError):
                        read_archive(self.archive, destination=destination)
                    self.assertEqual(list(self.root.iterdir()), [self.archive])

    def test_changed_store_during_consent_or_write_cancels_export(self):
        self.save(bios_disk(), b"v" * 4096)

        def change(destination):
            change_payload(self.variables)
            return True

        with open_machine(self.machine) as disk, output_mode(), patch("archives._write_archive") as write:
            with self.assertRaisesRegex(ValueError, "changed"):
                export_archive(disk, self.archive, confirm_shared=change)
            write.assert_not_called()
        original = archives._write_archive

        def replace(disk, fd):
            info = original(disk, fd)
            self.variables.unlink()
            return info

        with patch("archives._write_archive", replace), self.assertRaisesRegex(ValueError, "changed"):
            create_archive(self.machine, self.archive)
        self.assertEqual(list(self.root.iterdir()), [self.machine])
