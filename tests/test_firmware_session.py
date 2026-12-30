# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""An EFI application and the BIOS sector report different serial events."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_session import LAUNCHER
from uefi_fixture import build_disk, build_iso


class FirmwareSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(tool) for tool in ("as", "ld", "qemu-system-x86_64")):
            raise unittest.SkipTest("Needs GNU binutils and QEMU")
        status = subprocess.run([LAUNCHER, "--json", "status"], capture_output=True)
        host = json.loads(status.stdout)
        if not (host["nil_sdk"] or host.get("native_planner")):
            raise unittest.SkipTest("Needs an SDK or packaged launcher")
        if not host.get("ovmf"):
            raise unittest.SkipTest("Needs the x86-64 OVMF 4 MiB firmware pair")
        cls.accels = ("tcg", "kvm") if os.environ.get("FISSION_TEST_KVM") == "1" else ("tcg",)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()

    def invoke(self, *args, reject=False):
        result = subprocess.run([LAUNCHER, "--json", *args], env=dict(os.environ, TMPDIR=str(self.scratch)),
                                cwd=self.base, capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode == 0, not reject, (result.stdout, result.stderr))
        self.assertEqual(list(self.scratch.iterdir()), [])
        if reject:
            self.assertEqual(result.stdout, "")
            self.assertIn("boot entry", result.stderr)
        return [json.loads(row) for row in result.stdout.splitlines()]

    def boot(self, image, firmware, *options):
        event = "boot.ready" if firmware == "uefi" else "bios.ready"
        for accel in self.accels:
            with self.subTest(accel=accel, image=image.name, firmware=firmware):
                frame = self.base / f"{image.name}-{firmware}-{accel}.png"
                rows = self.invoke("verify", image, "--accel", accel, *options, "--settle", "0",
                                   "--expect-event", event, "--timeout", "60", "--capture", frame)
                self.assertEqual([r["event"] for r in rows], [
                    "plan", "start", "serial", "status", "pause", "screen", "resume", "shutdown"])
                self.assertEqual(rows[0]["firmware"], firmware)
                self.assertEqual(rows[0]["cdrom"], "--cdrom" in options)
                self.assertEqual(rows[2]["observed"], event)
                self.assertEqual(rows[-1]["state"], "stopped")
                self.assertTrue(frame.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_dual_disc_keeps_bios_and_can_boot_the_efi_section(self):
        disc = build_iso(self.base / "dual,format=invalid.iso", dual=True)
        original = disc.read_bytes()
        self.boot(disc, "bios")
        self.boot(disc, "uefi", "--firmware", "uefi")
        self.assertEqual(disc.read_bytes(), original)

    def test_installer_controls_firmware_for_this_boot_only(self):
        disc = build_iso(self.base / "installer.iso")
        original = disc.read_bytes()
        self.invoke("verify", disc, "--firmware", "bios", reject=True)
        self.boot(disc, "uefi")
        target = self.base / "Blank.fission"
        self.invoke("create", disc, target, "--capacity", "1")
        plan, = self.invoke("inspect", target, "--cdrom", disc)
        self.assertEqual((plan["boot_modes"], plan["firmware"]), (["uefi"], "uefi"))
        self.invoke("verify", target, "--cdrom", disc, "--firmware", "bios", reject=True)
        self.boot(target, "uefi", "--cdrom", disc)
        plan, = self.invoke("inspect", target)
        self.assertEqual((plan["boot_modes"], plan["firmware"]), (["bios", "uefi"], "bios"))
        self.assertEqual(disc.read_bytes(), original)
        self.assertEqual((target / "disk.img").stat().st_size, 1024**3)

    def test_saved_disk_boots_the_fallback_loader_without_the_source(self):
        source = build_disk(self.base / "fallback.img")
        target = self.base / "EFI.fission"
        self.invoke("create", source, target)
        source.unlink()
        original = (target / "disk.img").read_bytes()
        self.boot(target, "uefi", "--firmware", "uefi")
        self.assertEqual((target / "disk.img").read_bytes(), original)
        self.assertEqual(self.invoke("inspect", target)[0]["firmware"], "bios")


if __name__ == "__main__":
    unittest.main()
