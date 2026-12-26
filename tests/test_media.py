# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

import fcntl
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from media import open_media, qemu_args


def bios_disk():
    return bytes(510) + b"\x55\xaa"


def hybrid_disc():
    data = bytearray(20 * 2048)
    data[:512] = bios_disk()
    data[16 * 2048:16 * 2048 + 7] = b"\x01CD001\x01"
    boot = 17 * 2048
    marker = b"\x00CD001\x01EL TORITO SPECIFICATION"
    data[boot:boot + len(marker)] = marker
    struct.pack_into("<I", data, boot + 71, 18)
    catalog = 18 * 2048
    data[catalog] = 1
    data[catalog + 28:catalog + 33] = b"\xaa\x55\x55\xaa\x88"
    struct.pack_into("<HI", data, catalog + 38, 1, 19)
    return data


def qcow_header(version=3):
    data = bytearray(3 * 65536 + 8)
    struct.pack_into(">4sI", data, 0, b"QFI\xfb", version)
    struct.pack_into(">IQ", data, 20, 16, 1 << 24)
    struct.pack_into(">IQQI", data, 36, 1, 3 * 65536, 65536, 1)
    if version == 3:
        struct.pack_into(">IIII", data, 96, 4, 112, 0, 0)
        struct.pack_into(">II", data, 112, 0x6803F857, 48)
    return data


class MediaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "guest,readonly=off.iso"

    def reject(self, data):
        self.path.write_bytes(data)
        with self.assertRaises(ValueError), open_media(str(self.path)):
            self.fail("unexpectedly opened rejected image")

    def test_fd_is_read_only_and_pinned_across_replacement(self):
        self.path.write_bytes(bios_disk())
        with open_media(str(self.path)) as media:
            self.assertEqual((media.kind, media.size), ("raw", 512))
            flags = fcntl.fcntl(media.fd, fcntl.F_GETFL)
            self.assertEqual(flags & os.O_ACCMODE, os.O_RDONLY)
            self.assertTrue(flags & os.O_NONBLOCK)
            self.assertFalse(os.get_inheritable(media.fd))
            self.path.unlink()
            self.path.write_bytes(b"replaced")
            self.assertEqual(os.pread(media.fd, 512, 0), bios_disk())
            args = qemu_args(media, "anomalous", 256, 1, "tcg", False)
            self.assertNotIn(self.path.name, " ".join(args))
            self.assertIn(f"file=/proc/self/fd/{media.fd},format=raw,snapshot=on", args)
        with self.assertRaises(OSError):
            os.fstat(media.fd)

    def test_special_files_and_symlinks_are_rejected(self):
        image = self.path.with_suffix(".img")
        image.write_bytes(bios_disk())
        self.path.symlink_to(image)
        fifo = self.path.with_suffix(".fifo")
        os.mkfifo(fifo)
        for path in (self.path, self.path.parent, fifo, "/dev/null"):
            with self.subTest(path=path), self.assertRaises(ValueError), open_media(str(path)):
                self.fail("opened a non-regular file")

    def test_unknown_and_truncated_images(self):
        for data in (b"", bytes(512), bios_disk() + b"x", b"QFI\xfb", qcow_header()[:512]):
            self.reject(data)

    def test_hybrid_cd_takes_precedence_over_disk_signature(self):
        self.path.write_bytes(hybrid_disc())
        with open_media(str(self.path)) as media:
            self.assertEqual(media.kind, "iso")
            args = qemu_args(media, "iso", 512, 1, "tcg", False)
            self.assertIn(f"file=/proc/self/fd/{media.fd},format=raw,media=cdrom,readonly=on", args)
            self.assertIn("order=d", args)

    def test_nonbootable_or_damaged_iso_is_not_treated_as_raw(self):
        for offset in (17 * 2048, 18 * 2048 + 28, 18 * 2048 + 32, 18 * 2048 + 40):
            with self.subTest(offset=offset):
                data = hybrid_disc()
                data[offset] ^= 0xff
                self.reject(data)
        self.reject(hybrid_disc()[:-2048])

    def test_clean_standalone_qcow_versions(self):
        for version in (2, 3):
            self.path.write_bytes(qcow_header(version))
            with open_media(str(self.path)) as media:
                self.assertEqual((media.kind, media.size), ("qcow2", 3 * 65536 + 8))
                args = qemu_args(media, "lambda", 2048, 2, "kvm", True)
                self.assertIn(
                    f"file=/proc/self/fd/{media.fd},format=qcow2,if=virtio,snapshot=on", args
                )
                self.assertIn("gtk,gl=off", args)
                self.assertIn("host", args)
                self.assertIn("virtio-vga,edid=off,xres=1280,yres=800", args)

    def test_reject_backing_data_encryption_snapshots_and_unsupported_features(self):
        for offset, value in (
            (7, 4), (15, 1), (19, 1), (23, 8), (35, 1), (63, 1), (71, 1),
            (39, 0), (47, 5), (55, 1), (59, 0), (79, 1), (79, 2), (79, 4), (87, 1),
            (95, 1), (99, 99), (103, 255), (104, 1),
        ):
            with self.subTest(offset=offset, value=value):
                data = qcow_header()
                data[offset] = value
                self.reject(data)
        data = qcow_header()
        struct.pack_into(">II", data, 112, 0x44415441, 8)  # External data extension.
        self.reject(data)
        struct.pack_into(">II", data, 112, 0x6803F857, 48 * 2000)
        self.reject(data)

    def test_restrict_resources_profiles_and_devices(self):
        self.path.write_bytes(bios_disk())
        with open_media(str(self.path)) as media:
            for request in (
                ("iso", 128, 1, "tcg", False), ("unlisted", 128, 1, "tcg", False),
                ("anomalous", 63, 1, "tcg", False), ("anomalous", 4097, 1, "tcg", False),
                ("anomalous", 128, True, "tcg", False), ("anomalous", 128, 5, "tcg", False),
                ("anomalous", 128, 1, "tcg,x=y", False), ("anomalous", 128, 1, "tcg", "gtk"),
            ):
                with self.subTest(request=request), self.assertRaises(ValueError):
                    qemu_args(media, *request)
            args = qemu_args(media, "anomalous", 64, 4, "tcg", False)
            for flag in ("-nic", "-monitor", "-display"):
                self.assertEqual(args[args.index(flag) + 1], "none")
            self.assertIn("-nodefaults", args)
            self.assertIn("spawn=deny", args[args.index("-sandbox") + 1])
            for flag in ("-qmp", "-serial", "-chardev", "-netdev", "-virtfs"):
                self.assertNotIn(flag, args)


if __name__ == "__main__":
    unittest.main()
