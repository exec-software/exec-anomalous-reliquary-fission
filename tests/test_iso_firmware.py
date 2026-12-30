# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Select only the firmware declared by the reviewed optical boot catalogue."""

import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from media import Media, MediaChanged, _identify, check_source, open_media
from test_media import bios_disk, hybrid_disc, qcow_header


CATALOG = 18 * 2048
EFI = 0xef


def boot(lba=20, sectors=4, media=0):
    entry = bytearray(32)
    struct.pack_into("<BB4xHI", entry, 0, 0x88, media, sectors, lba)
    return entry


def section(platform=EFI, entries=1, final=True):
    return struct.pack("<BBH28x", 0x91 if final else 0x90, platform, entries)


def disc(platform, *entries):
    image = hybrid_disc() + bytearray(2 * 2048)
    header = bytearray(32)
    header[:2] = bytes((1, platform))
    header[30:] = b"\x55\xaa"
    struct.pack_into("<H", header, 28, -sum(struct.unpack("<16H", header)) & 0xffff)
    catalog = header + b"".join(entries)
    image[CATALOG:CATALOG + len(catalog)] = catalog
    return image


class IsoFirmwareTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "installer.iso"

    def assert_modes(self, data, modes, kind="iso"):
        self.path.write_bytes(data)
        with open_media(self.path) as image:
            self.assertEqual(image.kind, kind)
            self.assertEqual(_identify(image.fd, image.size), kind)
            self.assertEqual(image.boot_modes, modes)
            check_source(image)

    def reject(self, data):
        self.path.write_bytes(data)
        with self.assertRaises(ValueError), open_media(self.path):
            self.fail("accepted a damaged or unbootable optical catalogue")

    def test_disk_firmware_is_a_choice_and_existing_bios_hybrids_stay_bios(self):
        self.assert_modes(bios_disk(), ("bios", "uefi"), "raw")
        self.assert_modes(qcow_header(), ("bios", "uefi"), "qcow2")
        self.assertEqual(Media(0, "raw", 512, True).boot_modes, ("bios", "uefi"))
        self.assert_modes(hybrid_disc(), ("bios",))

    def test_efi_default_or_declared_section_and_dual_disc(self):
        self.assert_modes(disc(EFI, boot()), ("uefi",))
        self.assert_modes(disc(0, bytes(32), section(), boot()), ("uefi",))
        self.assert_modes(disc(0, boot(19), section(), boot()), ("bios", "uefi"))
        self.assert_modes(disc(0, boot(19), section(1, 2, False), bytes(32), boot(21),
                               section(entries=2), bytes(32), boot()), ("bios", "uefi"))

    def test_efi_short_counts_cover_the_remaining_disc(self):
        for count in (0, 1, 4):
            with self.subTest(count=count):
                self.assert_modes(disc(EFI, boot(21, count)), ("uefi",))
                self.reject(disc(EFI, boot(22, count)))
        self.reject(disc(EFI, boot(21, 5)))
        self.reject(disc(0, boot(19, 0)))

    def test_rejects_unbootable_emulated_ambiguous_and_overrunning_entries(self):
        for data in (
            disc(EFI, bytes(32)), disc(1, boot()), disc(EFI, boot(0)),
            disc(EFI, boot(0xffffffff)), disc(EFI, boot(sectors=65535)),
            disc(EFI, boot(media=4)), disc(EFI, boot(), section(), boot(21)),
            disc(0, bytes(32), boot()), disc(0, bytes(32), section(1), boot()),
            disc(0, bytes(32), section(), boot(media=1)),
            disc(0, bytes(32), section(entries=0), boot()),
            disc(0, bytes(32), section(entries=2), boot(), boot(21)),
            disc(0, bytes(32), section(final=False), boot()),
            disc(0, bytes(32), section(), boot(21, 4))[:-1],
            disc(EFI, boot())[:CATALOG + 63],
        ):
            with self.subTest(catalog=data[CATALOG:CATALOG + 128]):
                self.reject(data)

    def test_bad_validation_entry_never_falls_back_to_hybrid_disk_signature(self):
        for offset in (0, 1, 28, 30, 31, 32):
            data = disc(EFI, boot())
            data[CATALOG + offset] ^= 0xff
            with self.subTest(offset=offset):
                self.reject(data)

    def test_bad_optional_section_does_not_remove_a_valid_bios_default(self):
        for extra in ((section(), boot(48)), (section(entries=65535), boot()),
                      (section(), boot(media=4)), (section(final=False), boot())):
            self.assert_modes(disc(0, boot(19), *extra), ("bios",))

    def test_only_the_first_catalogue_block_is_read(self):
        self.path.write_bytes(disc(0, bytes(32), section(entries=62), bytes(61 * 32), boot()))
        with patch("media.os.pread", wraps=os.pread) as read:
            with self.assertRaises(ValueError), open_media(self.path):
                self.fail("accepted an entry beyond the catalog sector")
        self.assertLessEqual(sum(call.args[1] for call in read.call_args_list), 512 + 7 + 75 + 2048)

    def test_same_size_and_mtime_cannot_change_the_reviewed_firmware(self):
        data = disc(0, boot(19), section(), boot())
        self.path.write_bytes(data)
        with open_media(self.path) as image:
            before = self.path.stat()
            self.assertEqual(image.boot_modes, ("bios", "uefi"))
            self.path.write_bytes(disc(0, boot(19)))
            os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
            with self.assertRaises(MediaChanged):
                check_source(image)
            self.path.write_bytes(data)
            os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
            with self.assertRaises(MediaChanged):
                check_source(image)


if __name__ == "__main__":
    unittest.main()
