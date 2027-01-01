# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Bounded, offline backup and recovery on Linux and removable storage."""

from dataclasses import replace
import fcntl
import hashlib
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import archives
from archives import create_archive, read_archive
from machine import capacity_bytes, create_machine, create_snapshot, open_machine, open_snapshot
from media import open_media
from storage import GIB, StorageError, storage
from test_media import bios_disk, hybrid_disc, qcow_header


def sealed(data):
    return data + hashlib.sha256(data).digest()


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "Lab.fission"
        self.snapshot = self.root / "Last.fission-snapshot"
        self.output = self.root / "Lab copy.fission-archive"
        self.target = self.root / "Recovered.fission"

    def save(self, data):
        p = self.root / "input"
        p.write_bytes(data)
        with open_media(p) as image, create_machine(self.source, image, capacity_bytes(image)):
            pass
        p.unlink()

    def refuse(self):
        before = set(self.root.iterdir())
        for destination in (None, self.target):
            with self.assertRaises((ValueError, OSError)):
                read_archive(self.output, destination=destination)
            self.assertEqual(set(self.root.iterdir()), before)

    def test_complete_sparse_disk_and_only_disk_are_recovered(self):
        data = bios_disk() + bytes(8 * 1024**2 - 1024) + b"x" * 512
        self.save(data)
        (self.source / "unrelated").write_text("Private settings", encoding="ascii")
        result = create_archive(self.source / "machine.fission", self.output)
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertLess(result.archive_bytes, len(data) // 10)
        self.assertEqual(result.digest, hashlib.sha256(data).hexdigest())
        header, payload = self.output.read_bytes().split(b"\n", 1)
        self.assertEqual(header, f"fission.archive.v1 raw {len(data)} {len(data)} {result.digest}".encode())
        self.assertEqual(payload[-32:], hashlib.sha256(header + b"\n" + payload[:-32]).digest())
        self.assertEqual(zlib.decompress(payload[:-32]), data)
        with patch("archives._create_bundle", side_effect=AssertionError("verification tried to stage a disk")):
            self.assertEqual(read_archive(self.output), result)
        self.assertEqual(read_archive(self.output, destination=self.target), result)
        self.assertEqual({p.name for p in self.target.iterdir()}, {"disk.img", "machine.fission"})
        with open_machine(self.target) as disk:
            self.assertLess(os.fstat(disk.fd).st_blocks * 512, len(data))
            self.assertEqual(os.pread(disk.fd, len(data), 0), data)

    @unittest.skipUnless(shutil.which("qemu-img"), "Needs qemu-img")
    def test_large_sparse_install_snapshot_archive_and_restore(self):
        source = self.root / "Install.iso"
        source.write_bytes(hybrid_disc())
        with open_media(source) as iso, create_machine(self.source, iso, 256 * GIB, disk_format="qcow2"):
            pass
        with open_machine(self.source) as disk:
            create_snapshot(self.snapshot, disk)
        result = create_archive(self.snapshot, self.output)
        self.assertEqual(result.capacity, 256 * GIB)
        self.assertLess(result.length, GIB)
        self.assertEqual(read_archive(self.output, destination=self.target), result)
        with open_machine(self.target) as disk:
            self.assertEqual((disk.kind, disk.size), ("qcow2", 256 * GIB))
            self.assertLess(os.fstat(disk.fd).st_blocks * 512, GIB)
        self.assertEqual(storage(self.root).used, 3 * 256 * GIB)

    def test_archive_header_bounds_large_raw_and_qcow2_lengths(self):
        # Check the byte counts alone, without hashing a full 256 GiB raw disk.
        for kind, length in (("raw", 256 * GIB), ("qcow2", 257 * GIB)):
            info = archives.Archive(kind, 256 * GIB, length, "0" * 64, 0)
            self.output.write_bytes(sealed(info.header() + b"x"))
            with self.output.open("rb") as stream:
                self.assertEqual(archives._header(stream.fileno()).length, length)
            self.output.write_bytes(sealed(replace(info, length=length + 1).header() + b"x"))
            with self.output.open("rb") as stream, self.assertRaisesRegex(ValueError, "length"):
                archives._header(stream.fileno())

    def test_incompressible_blocks_and_uppercase_extension(self):
        data = bios_disk() + os.urandom(2 * 1024**2)
        self.save(data)
        output = self.output.with_suffix(".FISSION-ARCHIVE")
        result = create_archive(self.source, output, allow_shared=True)
        self.assertGreater(result.archive_bytes, len(data))
        self.assertEqual(read_archive(output, destination=self.target), result)
        self.assertEqual((self.target / "disk.img").read_bytes(), data)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)

    def test_reject_extra_streams_excess_output_and_bad_geometry(self):
        data = bios_disk()
        digest = hashlib.sha256(data).hexdigest()
        header = f"fission.archive.v1 raw 512 512 {digest}\n".encode()
        body = zlib.compress(data)
        for bad in (b"", header, header + body[:-1], header + body + b"x", header + body * 2,
                    header + zlib.compress(data[:-1]), header + zlib.compress(bytes(65536)),
                    header.replace(b"raw", b"iso") + body, header.replace(b"512", b"0512") + body,
                    header.replace(b"512", b"513") + body, header.replace(b"512", b"274877907456") + body,
                    header.replace(b"raw 512", b"raw 1024") + body,
                    header.replace(b"v1", b"v2") + body, header + zlib.compress(bytes(512))):
            with self.subTest(size=len(bad), prefix=bad[:34]):
                self.output.write_bytes(sealed(bad))
                self.refuse()

    def test_file_damage_even_when_disk_bytes_are_identical(self):
        data = bios_disk()
        self.save(data)
        create_archive(self.source, self.output)
        original = self.output.read_bytes()
        header = original.split(b"\n", 1)[0] + b"\n"
        # Stored deflate blocks have ignored alignment bits in the first
        # block header. A bit flip there never changes the recovered disk.
        payload = zlib.compress(data, level=0)
        padded = bytearray(sealed(header + payload))
        padded[len(header) + 2] ^= 0x80
        self.assertEqual(zlib.decompress(padded[len(header):-32]), data)
        for changed in (padded, original[:-32], original[:-1] + bytes([original[-1] ^ 1])):
            self.output.write_bytes(changed)
            self.refuse()

    def test_qcow2_layout_checked_even_if_digest_matches(self):
        for change in ("backing", "geometry", "extension"):
            data = qcow_header()
            if change == "backing":
                data[15] = 1
            elif change == "extension":
                data[112] = 1
            else:
                data[28] = 2
            digest = hashlib.sha256(data).hexdigest()
            line = f"fission.archive.v1 qcow2 {1 << 24} {len(data)} {digest}\n"
            self.output.write_bytes(sealed(line.encode() + zlib.compress(data)))
            self.refuse()

    def test_busy_source_and_damaged_snapshot_cannot_be_archived(self):
        self.save(bios_disk())
        with open_machine(self.source) as disk:
            with self.assertRaisesRegex(ValueError, "in use"):
                create_archive(self.source, self.output)
            create_snapshot(self.snapshot, disk)
        with open_snapshot(self.snapshot), self.assertRaisesRegex(ValueError, "in use"):
            create_archive(self.snapshot, self.output)
        (self.snapshot / "disk.img").write_bytes(bytes(512))
        with self.assertRaisesRegex(ValueError, "checksum"):
            create_archive(self.snapshot / "snapshot.fission", self.output)
        self.assertEqual(set(self.root.iterdir()), {self.source, self.snapshot})

    def test_exfat_mode_requires_consent_before_writing_and_writable_files_are_refused(self):
        self.save(bios_disk())
        mkstemp = tempfile.mkstemp

        def shared(*args, **kwargs):
            fd, path = mkstemp(*args, **kwargs)
            os.fchmod(fd, mode)
            return fd, path

        with patch("archives.tempfile.mkstemp", shared):
            mode = 0o755
            with patch("archives._write_archive") as write, self.assertRaisesRegex(ValueError, "--allow-shared"):
                create_archive(self.source, self.output)
            write.assert_not_called()
            mode = 0o777
            with self.assertRaisesRegex(ValueError, "modify"):
                create_archive(self.source, self.output, allow_shared=True)
            self.assertEqual(set(self.root.iterdir()), {self.source})
            mode = 0o755
            result = create_archive(self.source, self.output, allow_shared=True)
        self.assertEqual(read_archive(self.output), result)

    def test_quota_checks_virtual_capacity_before_expansion(self):
        self.save(qcow_header())
        create_archive(self.source, self.output)
        self.assertEqual(storage(self.root).used, 1 << 24)
        target = self.root / "Full"
        target.mkdir()
        storage(target, 1)
        with open_machine(self.source) as disk:
            create_snapshot(target / "Existing.fission-snapshot", disk)
        # A correctly formed large qcow2 archive exceeds the remaining
        # capacity even though the physical file is small.
        data = qcow_header()
        data[24:32] = GIB.to_bytes(8, "big")
        data[36:40] = (2).to_bytes(4, "big")
        data.extend(bytes(8))
        digest = hashlib.sha256(data).hexdigest()
        line = f"fission.archive.v1 qcow2 {GIB} {len(data)} {digest}\n".encode()
        self.output.write_bytes(sealed(line + zlib.compress(data)))
        self.assertEqual(read_archive(self.output).capacity, GIB)
        with patch("archives._expand") as expand, self.assertRaises(StorageError):
            read_archive(self.output, destination=target / "Copy.fission")
        expand.assert_not_called()
        self.assertEqual(storage(target).used, 1 << 24)

    def test_reject_link_device_parent_and_nested_output(self):
        self.save(bios_disk())
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        for path in (alias / self.output.name, self.source / self.output.name):
            with self.assertRaises((ValueError, OSError)):
                create_archive(self.source, path)
        self.output.symlink_to(self.source / "disk.img")
        self.refuse()
        self.output.unlink()
        os.mkfifo(self.output)
        self.refuse()
        self.output.unlink()
        create_archive(self.source, self.output)
        os.link(self.output, self.root / "copy")
        self.refuse()

    def test_archive_is_never_source_media_even_with_a_boot_signature(self):
        self.output.write_bytes(bios_disk())
        renamed = self.root / "renamed.img"
        marker = b"fission.archive.v1 "
        renamed.write_bytes(marker + bios_disk()[len(marker):])
        for path in (self.output, renamed):
            with self.assertRaisesRegex(ValueError, "restore-archive"), open_media(path):
                self.fail("Opened an archive as guest media")

    def test_exclusive_writer_and_changed_archive_stop_recovery(self):
        self.save(bios_disk())
        create_archive(self.source, self.output)
        with self.output.open("rb") as reader:
            fcntl.flock(reader, fcntl.LOCK_EX)
            self.refuse()
        expand = archives._expand

        def change(*args):
            expand(*args)
            with self.output.open("ab") as stream:
                stream.write(b"unexpected")

        with patch("archives._expand", change), self.assertRaisesRegex(ValueError, "changed"):
            read_archive(self.output, destination=self.target)
        self.assertEqual(set(self.root.iterdir()), {self.source, self.output})

    def test_failed_and_corrupted_transfers_never_publish(self):
        self.save(bios_disk())
        original = os.fsync

        def corrupt(fd):
            original(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode) and os.pread(fd, 16, 0).startswith(b"fission.archive"):
                os.pwrite(fd, b"x", 0)

        with patch("archives.os.fsync", corrupt), self.assertRaises(ValueError):
            create_archive(self.source, self.output)
        with patch("archives._write_archive", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            create_archive(self.source, self.output)
        self.assertEqual(set(self.root.iterdir()), {self.source})
        create_archive(self.source, self.output)
        for write, error in ((lambda fd, data, offset: 0, OSError),
                             (lambda fd, data, offset: len(data), ValueError)):
            with patch("archives.os.pwrite", write), self.assertRaises(error):
                read_archive(self.output, destination=self.target)
            self.assertEqual(set(self.root.iterdir()), {self.source, self.output})

    def test_publish_race_does_not_replace_an_existing_file(self):
        self.save(bios_disk())
        publish = archives._publish

        def race(*args):
            self.output.write_bytes(b"other")
            publish(*args)

        with patch("archives._publish", race), self.assertRaises(FileExistsError):
            create_archive(self.source, self.output)
        self.assertEqual(self.output.read_bytes(), b"other")
        self.assertEqual(set(self.root.iterdir()), {self.source, self.output})
