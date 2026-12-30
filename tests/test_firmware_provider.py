# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the two flash devices and verify that the template stays private."""

from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from machine import create_machine, open_machine
from media import Media, open_media
from provider import Refused, _guest_firmware, has_ovmf, launch
from test_media import bios_disk, hybrid_disc


class FirmwareProviderTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.code = self.folder / "OVMF_CODE_4M.fd"
        self.template = self.folder / "OVMF_VARS_4M.fd"
        self.source = Media(-1, "raw", 512)
        host = patch("provider._OVMF", self.folder)
        host.start()
        self.addCleanup(host.stop)

    def install(self):
        with self.code.open("wb") as stream:
            stream.truncate(3653632)
        self.template.write_bytes(b"a" * 540672)

    def test_private_variable_store_is_fresh_writable_and_closed_at_exit(self):
        self.install()
        self.assertTrue(has_ovmf())
        with ExitStack() as first, ExitStack() as second:
            args, (code, writable), store = _guest_firmware(first, self.folder, "uefi", self.source)
            self.assertIsNone(store)
            self.assertEqual(args, [
                "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file=/proc/self/fd/{code}",
                "-drive", f"if=pflash,unit=1,format=raw,file=/proc/self/fd/{writable}"])
            self.assertEqual(fcntl.fcntl(code, fcntl.F_GETFL) & os.O_ACCMODE, os.O_RDONLY)
            self.assertTrue(os.path.samestat(os.fstat(code), self.code.stat()))
            self.assertFalse(os.path.samestat(os.fstat(writable), self.template.stat()))
            self.assertEqual(os.fstat(writable).st_nlink, 0)
            self.assertEqual(os.pread(writable, 540673, 0), self.template.read_bytes())
            os.pwrite(writable, b"guest", 0)
            _, (_, fresh), _ = _guest_firmware(second, self.folder, "uefi", self.source)
            self.assertEqual(os.pread(writable, 5, 0), b"guest")
            self.assertEqual(os.pread(fresh, 5, 0), b"aaaaa")
            self.assertEqual(self.template.read_bytes(), b"a" * 540672)
        for fd in (code, writable, fresh):
            with self.assertRaises(OSError):
                os.fstat(fd)
        self.assertEqual(set(self.folder.iterdir()), {self.code, self.template})

    def test_missing_broken_or_redirected_pair_never_falls_back(self):
        with ExitStack() as files:
            self.assertEqual(_guest_firmware(files, self.folder, "bios", self.source), ([], (), None))
        for fault in ("missing", "short", "wrong-size", "link", "pipe"):
            with self.subTest(fault=fault):
                if fault != "missing":
                    self.install()
                    if fault == "short":
                        self.template.write_bytes(b"a")
                    elif fault == "wrong-size":
                        self.template.write_bytes(b"a" * 4096)
                    else:
                        self.template.unlink()
                        if fault == "link":
                            self.template.symlink_to(self.code)
                        else:
                            os.mkfifo(self.template)
                self.assertFalse(has_ovmf())
                with ExitStack() as files, self.assertRaises(Refused):
                    _guest_firmware(files, self.folder, "uefi", self.source)
                self.template.unlink(missing_ok=True)

    def test_provider_rechecks_the_medium_and_firmware_before_starting_qemu(self):
        self.install()
        disc = self.folder / "bios.iso"
        disc.write_bytes(hybrid_disc())
        with open_media(disc) as source, patch("provider.subprocess.Popen") as spawn:
            for mode in ("uefi", "auto", str(self.code), None):
                plan = dict(profile="iso", memory_mib=512, cpus=1, accelerator="tcg", firmware=mode)
                with self.subTest(mode=mode), self.assertRaises(Refused), launch("qemu", source, plan, Mock()):
                    self.fail("An incompatible firmware reached the guest.")
            spawn.assert_not_called()

    @unittest.skipUnless(shutil.which("qemu-system-x86_64"), "Needs QEMU")
    def test_cancelled_display_and_refused_first_dispatch_leave_no_variables(self):
        self.install()
        source = self.folder / "source.img"
        source.write_bytes(bios_disk() + bytes(512))
        target = self.folder / "Target.fission"
        with open_media(source) as image, create_machine(target, image, image.size):
            pass
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg", firmware="uefi")
        original = set(target.iterdir())
        for refusal in ("frame", "guard"):
            with self.subTest(refusal=refusal), open_machine(target) as machine:
                with launch(shutil.which("qemu-system-x86_64"), machine, plan,
                            Mock(return_value={"expected": "running"})) as guest:
                    self.assertFalse((target / "uefi-vars.fd").exists())
                    if refusal == "guard":
                        guard = Mock(return_value=False)
                        with self.assertRaisesRegex(Refused, "no longer current"):
                            guest.act("start", guard=guard)
                        guard.assert_called_once_with("prelaunch")
                    self.assertEqual(guest.state(), "prelaunch")
                self.assertEqual(set(target.iterdir()), original)
