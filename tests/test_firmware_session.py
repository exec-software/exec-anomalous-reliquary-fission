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
        self.frames = 0

    def invoke(self, *args, reject=False):
        result = subprocess.run([LAUNCHER, "--json", *args], env=dict(os.environ, TMPDIR=str(self.scratch)),
                                cwd=self.base, capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode == 0, not reject, (result.stdout, result.stderr))
        self.assertEqual(list(self.scratch.iterdir()), [])
        if reject:
            self.assertEqual(result.stdout, "")
            self.assertIn("boot entry", result.stderr)
        return [json.loads(row) for row in result.stdout.splitlines()]

    def boot(self, image, firmware, *options, event=None, engines=None):
        event = event or ("boot.ready" if firmware == "uefi" else "bios.ready")
        for accel in engines or self.accels:
            with self.subTest(accel=accel, image=image.name, firmware=firmware):
                self.frames += 1
                frame = self.base / f"{self.frames}-{image.name}-{firmware}-{accel}.png"
                rows = self.invoke("verify", image, "--accel", accel, *options, "--settle", "0",
                                   "--expect-event", event, "--timeout", "60", "--capture", frame)
                self.assertEqual([r["event"] for r in rows], [
                    "plan", "start", "serial", "status", "pause", "screen", "resume", "shutdown"])
                self.assertEqual(rows[0]["firmware"], firmware)
                self.assertEqual(rows[0]["cdrom"], "--cdrom" in options)
                self.assertEqual(rows[2]["observed"], event)
                self.assertEqual(rows[-1]["state"], "stopped")
                self.assertTrue(frame.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_guest_variable_survives_installer_and_bios_override_only_on_its_machine(self):
        source = build_disk(self.base / "probe.img", variables=True)
        disc = build_iso(self.base / "dual.iso", dual=True)
        original = source.read_bytes(), disc.read_bytes()
        for accel in self.accels:
            target = self.base / f"Probe-{accel}.fission"
            self.invoke("create", source, target)
            store = target / "uefi-vars.fd"
            plan, = self.invoke("inspect", target, "--firmware", "uefi")
            self.assertEqual(plan["uefi_variables"], "create")
            self.assertFalse(store.exists())
            self.boot(target, "uefi", "--firmware", "uefi", event="vars.created", engines=(accel,))
            identity = store.stat()
            self.assertEqual(identity.st_mode & 0o777, 0o600)
            self.assertEqual(identity.st_size, Path("/usr/share/OVMF/OVMF_VARS_4M.fd").stat().st_size)
            # Only the CD can emit boot.ready. The disk already has a working
            # EFI loader and its own saved boot entry before we attach it.
            self.boot(target, "uefi", "--cdrom", disc, engines=(accel,))
            self.boot(target, "uefi", event="vars.found", engines=(accel,))
            saved = store.read_bytes()
            self.boot(target, "bios", "--cdrom", disc, "--firmware", "bios", engines=(accel,))
            self.assertEqual(store.read_bytes(), saved)
            self.assertTrue(os.path.samestat(identity, store.stat()))
            self.assertEqual(self.invoke("inspect", target)[0]["firmware"], "uefi")
            self.assertEqual((target / "disk.img").read_bytes(), original[0])
        # The same guest program in a new temporary session always starts clean.
        for _ in range(2):
            self.boot(source, "uefi", "--firmware", "uefi", event="vars.created")
        self.assertEqual((source.read_bytes(), disc.read_bytes()), original)

    def test_an_installer_writes_the_target_store_before_disk_only_boot(self):
        source = build_disk(self.base / "probe.img", variables=True)
        disc = build_iso(self.base / "install.iso", variables=True)
        for accel in self.accels:
            target = self.base / f"Install-{accel}.fission"
            self.invoke("create", source, target)
            self.boot(target, "uefi", "--cdrom", disc, event="vars.created", engines=(accel,))
            self.boot(target, "uefi", event="vars.found", engines=(accel,))

    def test_dual_disc_keeps_bios_and_can_boot_the_efi_section(self):
        disc = build_iso(self.base / "dual,format=invalid.iso", dual=True)
        original = disc.read_bytes()
        self.boot(disc, "bios")
        self.boot(disc, "uefi", "--firmware", "uefi")
        self.assertEqual(disc.read_bytes(), original)

    def test_installer_selects_uefi_and_the_saved_target_keeps_it(self):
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
        self.assertEqual((plan["boot_modes"], plan["firmware"]), (["bios", "uefi"], "uefi"))
        self.assertEqual(plan["uefi_variables"], "existing")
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
        self.assertEqual(self.invoke("inspect", target)[0]["firmware"], "uefi")


if __name__ == "__main__":
    unittest.main()
