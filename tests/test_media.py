# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

import fcntl
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from media import MAX_DISK_BYTES, QCOW_METADATA_BYTES, Media, MediaChanged, open_media, qemu_args
from provider import launch


def bios_disk():
    return bytes(510) + b"\x55\xaa"


def change_payload(path):
    """Change bytes in place without relying on filesystem timestamp resolution."""
    before = path.stat()
    with path.open("r+b") as stream:
        stream.seek(-1, os.SEEK_END)
        stream.write(b"x")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000))


def hybrid_disc(*, efi=False):
    data = bytearray(20 * 2048)
    data[:512] = bios_disk()
    data[16 * 2048:16 * 2048 + 7] = b"\x01CD001\x01"
    boot = 17 * 2048
    marker = b"\x00CD001\x01EL TORITO SPECIFICATION"
    data[boot:boot + len(marker)] = marker
    struct.pack_into("<I", data, boot + 71, 18)
    catalog = 18 * 2048
    data[catalog:catalog + 2] = bytes((1, 0xef if efi else 0))
    data[catalog + 30:catalog + 33] = b"\x55\xaa\x88"
    struct.pack_into("<H", data, catalog + 28, -sum(struct.unpack_from("<16H", data, catalog)) & 0xffff)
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

    def test_changed_inputs_are_refused_before_starting_qemu(self):
        for data, profile in ((bios_disk() + bytes(512), "anomalous"), (hybrid_disc(), "iso"),
                              (qcow_header(), "lambda")):
            self.path.write_bytes(data)
            plan = dict(profile=profile, memory_mib=128, cpus=1, accelerator="tcg")
            with self.subTest(profile=profile), open_media(self.path) as image, \
                    patch("provider.subprocess.Popen", side_effect=AssertionError("unexpected QEMU")) as spawn:
                change_payload(self.path)
                with self.assertRaisesRegex(ValueError, "changed"), launch("qemu", image, plan, None):
                    self.fail("launched changed media")
                spawn.assert_not_called()

    def test_restoring_metadata_cannot_reactivate_a_rejected_selection(self):
        data = bios_disk() + bytes(512)
        self.path.write_bytes(data)
        with open_media(self.path) as image:
            before = self.path.stat()
            change_payload(self.path)
            with self.assertRaises(MediaChanged):
                qemu_args(image, "anomalous", 128, 1, "tcg", False)
            self.path.write_bytes(data)
            os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
            with self.assertRaises(MediaChanged):
                qemu_args(image, "anomalous", 128, 1, "tcg", False)

    def test_revoked_selection_stays_closed_when_same_inode_and_fd_are_reused(self):
        self.path.write_bytes(bios_disk())
        with open_media(self.path) as old:
            pass
        with open_media(self.path) as fresh:
            self.assertEqual(old.fd, fresh.fd)
            for stale in (old, Media(fresh.fd, fresh.kind, fresh.size)):
                with self.assertRaises(ValueError):
                    qemu_args(stale, "anomalous", 128, 1, "tcg", False)
            qemu_args(fresh, "anomalous", 128, 1, "tcg", False)

    def test_recheck_headers_even_with_the_same_file_size_and_mtime(self):
        for data, profile, offset in ((bios_disk(), "anomalous", 510), (hybrid_disc(), "iso", 17 * 2048),
                                      (qcow_header(), "lambda", 15)):
            self.path.write_bytes(data)
            with self.subTest(profile=profile), open_media(self.path) as image:
                before = self.path.stat()
                with self.path.open("r+b") as writer:
                    writer.seek(offset)
                    writer.write(b"\x01")
                os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
                with self.assertRaisesRegex(ValueError, "changed"):
                    qemu_args(image, profile, 128, 1, "tcg", False)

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

    def test_install_requires_a_separate_read_only_disc_and_writable_saved_disk(self):
        self.path.write_bytes(hybrid_disc())
        self.path.chmod(0o600)
        disk = self.path.with_suffix(".img")
        disk.write_bytes(bytes(1024))
        disk.chmod(0o600)
        with open_media(self.path) as disc, disk.open("r+b") as target, self.path.open("r+b") as rw:
            saved = Media(target.fileno(), "raw", 1024, persistent=True)
            args = qemu_args(saved, "anomalous", 512, 2, "tcg", False, cdrom=disc)
            self.assertIn(f"file=/proc/self/fd/{saved.fd},format=raw,cache=writethrough", args)
            self.assertIn(f"file=/proc/self/fd/{disc.fd},format=raw,media=cdrom,readonly=on", args)
            self.assertIn("order=c,once=d", args)
            self.assertNotIn("snapshot=on", " ".join(args))
            self.assertNotIn(str(self.path), " ".join(args))
            for wrong in (
                Media(rw.fileno(), "iso", disc.size),
                Media(disc.fd, "iso", disc.size, persistent=True),
                Media(disc.fd, "raw", disc.size),
                Media(disc.fd, "iso", disc.size - 512),
            ):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    qemu_args(saved, "anomalous", 512, 2, "tcg", False, cdrom=wrong)
            # A hybrid ISO cannot serve as both target disk and source CD.
            hybrid = Media(rw.fileno(), "raw", disc.size, persistent=True)
            with self.assertRaises(ValueError):
                qemu_args(hybrid, "anomalous", 512, 2, "tcg", False, cdrom=disc)
            with self.assertRaises(ValueError):
                qemu_args(disc, "iso", 512, 2, "tcg", False, cdrom=disc)
            change_payload(self.path)
            with self.assertRaisesRegex(ValueError, "changed"):
                qemu_args(saved, "anomalous", 512, 2, "tcg", False, cdrom=disc)

    def test_read_only_source_cannot_turn_into_a_saved_disk(self):
        self.path.write_bytes(bios_disk())
        with open_media(self.path) as source:
            self.assertFalse(source.persistent)
            for mode in (True, 1, "yes"):
                with self.subTest(mode=mode), self.assertRaises(ValueError):
                    disk = Media(source.fd, source.kind, source.size, persistent=mode)
                    qemu_args(disk, "anomalous", 256, 1, "tcg", False)

    def test_qcow2_installer_keeps_virtio_and_ranks_both_uefi_devices(self):
        self.path.write_bytes(hybrid_disc(efi=True))
        disk = self.path.with_suffix(".qcow2")
        disk.write_bytes(qcow_header())
        disk.chmod(0o600)
        with open_media(self.path) as disc, disk.open("r+b") as target:
            saved = Media(target.fileno(), "qcow2", 1 << 24, persistent=True)
            args = qemu_args(saved, "lambda", 512, 1, "tcg", False, cdrom=disc, firmware="uefi")
            self.assertIn("pc,vmport=off", args)
            self.assertIn("virtio-vga,edid=off,xres=1280,yres=800", args)
            self.assertIn(f"file=/proc/self/fd/{saved.fd},format=qcow2,cache=writethrough,if=none,id=systemdisk", args)
            self.assertIn("virtio-blk-pci,drive=systemdisk,bootindex=2", args)
            self.assertIn(f"file=/proc/self/fd/{disc.fd},format=raw,media=cdrom,readonly=on,if=none,id=install", args)
            self.assertIn("ide-cd,drive=install,bus=ide.1,bootindex=1", args)
            self.assertNotIn("-boot", args)
            self.assertNotIn(str(self.path.parent), " ".join(args))
            self.assertNotIn("snapshot=on", " ".join(args))
            plain = qemu_args(saved, "lambda", 512, 1, "tcg", False, firmware="uefi")
            self.assertIn(f"file=/proc/self/fd/{saved.fd},format=qcow2,if=virtio,cache=writethrough", plain)
            self.assertEqual(plain.count("-drive"), 1)

    def test_qcow2_installer_rechecks_disc_and_saved_disk(self):
        self.path.write_bytes(hybrid_disc())
        disk = self.path.with_suffix(".qcow2")
        disk.write_bytes(qcow_header())
        disk.chmod(0o600)
        with open_media(self.path) as disc, disk.open("r+b") as target, open_media(disk) as temporary:
            saved = Media(target.fileno(), "qcow2", 1 << 24, persistent=True)
            args = qemu_args(saved, "lambda", 512, 1, "tcg", False, cdrom=disc)
            self.assertIn(f"file=/proc/self/fd/{saved.fd},format=qcow2,if=virtio,cache=writethrough", args)
            self.assertIn(f"file=/proc/self/fd/{disc.fd},format=raw,media=cdrom,readonly=on", args)
            self.assertIn("order=c,once=d", args)
            with self.assertRaises(ValueError):
                qemu_args(temporary, "lambda", 512, 1, "tcg", False, cdrom=disc)
            with self.assertRaises(ValueError):
                qemu_args(saved, "lambda", 512, 1, "tcg", False, cdrom=temporary)
            os.pwrite(saved.fd, b"\x01", 15)
            with self.assertRaisesRegex(ValueError, "backing"):
                qemu_args(saved, "lambda", 512, 1, "tcg", False, cdrom=disc)
            os.pwrite(saved.fd, b"\0", 15)
            change_payload(self.path)
            with self.assertRaises(MediaChanged):
                qemu_args(saved, "lambda", 512, 1, "tcg", False, cdrom=disc)

    def test_recheck_saved_disk_capacity_and_backing_files_at_launch(self):
        self.path.write_bytes(qcow_header())
        self.path.chmod(0o600)
        with self.path.open("r+b") as disk:
            saved = Media(disk.fileno(), "qcow2", 1 << 24, persistent=True)
            args = qemu_args(saved, "lambda", 256, 1, "tcg", False)
            self.assertIn(f"file=/proc/self/fd/{saved.fd},format=qcow2,if=virtio,cache=writethrough", args)
            for capacity in (512, 513, MAX_DISK_BYTES + 512):
                with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                    changed = Media(saved.fd, "qcow2", capacity, persistent=True)
                    qemu_args(changed, "lambda", 256, 1, "tcg", False)
            os.pwrite(saved.fd, b"\x01", 15)
            with self.assertRaisesRegex(ValueError, "backing"):
                qemu_args(saved, "lambda", 256, 1, "tcg", False)
            os.pwrite(saved.fd, b"\0", 15)
            disk.truncate(saved.size + QCOW_METADATA_BYTES + 1)
            with self.assertRaises(ValueError):
                qemu_args(saved, "lambda", 256, 1, "tcg", False)
            with self.assertRaises(ValueError):
                qemu_args(Media(saved.fd, "raw", 512, True), "anomalous", 256, 1, "tcg", False)

    def test_saved_disk_must_still_be_private_and_linked_at_launch(self):
        self.path.write_bytes(bios_disk())
        with self.path.open("r+b") as disk:
            saved = Media(disk.fileno(), "raw", 512, True)
            self.path.chmod(0o640)
            with self.assertRaisesRegex(ValueError, "private"):
                qemu_args(saved, "anomalous", 64, 1, "tcg", False)
            self.path.chmod(0o600)
            other = self.path.with_suffix(".link")
            os.link(self.path, other)
            with self.assertRaisesRegex(ValueError, "private"):
                qemu_args(saved, "anomalous", 64, 1, "tcg", False)
            other.unlink()
            self.path.unlink()
            with self.assertRaisesRegex(ValueError, "private"):
                qemu_args(saved, "anomalous", 64, 1, "tcg", False)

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
                self.assertIn("gtk,gl=off,grab-on-hover=off", args)
                self.assertIn("usb-tablet,bus=input.0", args)
                self.assertIn("host", args)
                self.assertIn("virtio-vga,edid=off,xres=1280,yres=800", args)

    def test_console_devices_follow_the_display_for_all_boot_profiles(self):
        for profile, image in (("iso", hybrid_disc()), ("lambda", qcow_header()), ("anomalous", bios_disk())):
            self.path.write_bytes(image)
            with self.subTest(profile=profile), open_media(str(self.path)) as media:
                def build(window, **options):
                    return qemu_args(media, profile, 512, 1, "tcg", window, **options)

                self.assertNotIn("qemu-xhci,id=input", build(False))
                self.assertNotIn("qemu-xhci,id=input", build(True, relative=True))
                self.assertIn("usb-tablet,bus=input.0", build(True))
                self.assertNotIn("virtio-vga-gl", build(True))
                accelerated = build(True, gpu=True)
                self.assertIn("gtk,gl=on,grab-on-hover=off", accelerated)
                self.assertNotIn("-vga", accelerated)
                self.assertEqual([v for v in accelerated if v.startswith("virtio-vga")], ["virtio-vga-gl"])
                for option in ("gpu", "relative"):
                    with self.assertRaises(ValueError):
                        build(False, **{option: True})
                    with self.assertRaises(ValueError):
                        build(True, **{option: 1})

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
                ("anomalous", 63, 1, "tcg", False), ("anomalous", 16385, 1, "tcg", False),
                ("anomalous", 128, True, "tcg", False), ("anomalous", 128, 9, "tcg", False),
                ("anomalous", 128, 1, "tcg,x=y", False), ("anomalous", 128, 1, "tcg", "gtk"),
            ):
                with self.subTest(request=request), self.assertRaises(ValueError):
                    qemu_args(media, *request)
            workstation = qemu_args(media, "anomalous", 16384, 8, "tcg", False)
            self.assertEqual(workstation[workstation.index("-m") + 1], "16384")
            self.assertEqual(workstation[workstation.index("-smp") + 1], "8")
            args = qemu_args(media, "anomalous", 64, 4, "tcg", False)
            for flag in ("-nic", "-monitor", "-display"):
                self.assertEqual(args[args.index(flag) + 1], "none")
            self.assertIn("-nodefaults", args)
            self.assertIn("spawn=deny", args[args.index("-sandbox") + 1])
            for flag in ("-qmp", "-serial", "-chardev", "-netdev", "-virtfs"):
                self.assertNotIn(flag, args)


if __name__ == "__main__":
    unittest.main()
