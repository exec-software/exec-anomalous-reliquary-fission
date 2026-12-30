# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""An EFI application and the BIOS sector report different serial events."""

import hashlib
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

    @unittest.skipUnless(shutil.which("qemu-img"), "Missing qemu-img")
    def test_installer_precedes_bootable_qcow2_then_disk_uses_its_saved_uefi_store(self):
        raw = build_disk(self.base / "probe.img", variables=True)
        source = self.base / "probe.qcow2"
        subprocess.run(["qemu-img", "convert", "-f", "raw", "-O", "qcow2", raw, source],
                       check=True, timeout=15)
        disc = build_iso(self.base / "installer.iso", dual=True)
        disc.chmod(0o400)
        original = source.read_bytes(), disc.read_bytes()
        for accel in self.accels:
            target = self.base / f"Bootable-{accel}.fission"
            self.invoke("create", source, target)
            self.boot(target, "uefi", "--firmware", "uefi", event="vars.created", engines=(accel,))
            store = target / "uefi-vars.fd"
            identity = store.stat()
            # The CD can report boot.ready only in UEFI mode. A disk-first
            # boot here would instead find the original nonvolatile marker.
            self.boot(target, "uefi", "--cdrom", disc, event="boot.ready", engines=(accel,))
            self.boot(target, "uefi", event="vars.found", engines=(accel,))
            self.assertTrue(os.path.samestat(identity, store.stat()))
            subprocess.run(["qemu-img", "compare", "-q", "-f", "qcow2", "-F", "raw",
                            target / "disk.qcow2", raw], check=True, timeout=15)
        self.assertEqual((source.read_bytes(), disc.read_bytes()), original)

    def test_an_installer_writes_the_target_store_before_disk_only_boot(self):
        source = build_disk(self.base / "probe.img", variables=True)
        disc = build_iso(self.base / "install.iso", variables=True)
        for accel in self.accels:
            target = self.base / f"Install-{accel}.fission"
            self.invoke("create", source, target)
            self.boot(target, "uefi", "--cdrom", disc, event="vars.created", engines=(accel,))
            self.boot(target, "uefi", event="vars.found", engines=(accel,))

    def test_recovered_guests_find_the_original_uefi_variable_without_a_firmware_override(self):
        source = build_disk(self.base / "probe.img", variables=True)
        original = source.read_bytes()
        machine = self.base / "Original.fission"
        snapshot = self.base / "Saved.fission-snapshot"
        self.invoke("create", source, machine)
        self.boot(machine, "uefi", "--firmware", "uefi", event="vars.created", engines=("tcg",))
        saved = (machine / "uefi-vars.fd").read_bytes()
        expected = dict(media="raw", capacity=len(original), sha256=hashlib.sha256(original).hexdigest(),
                        uefi_variables_bytes=len(saved))
        self.assertEqual(self.invoke("snapshot", machine, snapshot), [dict(event="snapshot", **expected)])
        self.assertEqual(self.invoke("check-snapshot", snapshot), [dict(event="checked", **expected)])
        copies = [("Snapshot", "restore", snapshot, expected)]
        for label, disk in (("Machine archive", machine), ("Snapshot archive", snapshot)):
            archive = self.base / f"{label}.fission-archive"
            result = self.invoke("archive", disk, archive)
            packed = dict(expected, archive_bytes=archive.stat().st_size)
            self.assertEqual(result, [dict(event="archived", **packed)])
            self.assertEqual(self.invoke("check-archive", archive), [dict(event="checked", **packed)])
            copies.append((label, "restore-archive", archive, packed))

        for label, command, backup, details in copies:
            with self.subTest(backup=label):
                recovered = self.base / f"{label}.fission"
                self.assertEqual(self.invoke(command, backup, recovered), [dict(event="restored", **details)])
                store = recovered / "uefi-vars.fd"
                self.assertEqual(store.read_bytes(), saved)
                self.assertEqual(store.stat().st_nlink, 1)
                self.assertEqual(store.stat().st_mode & 0o777, 0o600)
                # The probe only reports vars.found when GetVariable succeeds
                # before any write. A fresh template would report vars.created.
                self.boot(recovered, "uefi", event="vars.found")
                self.assertEqual((recovered / "disk.img").read_bytes(), original)
        for disk in (machine, snapshot):
            self.assertEqual((disk / "uefi-vars.fd").read_bytes(), saved)
            self.assertEqual((disk / "disk.img").read_bytes(), original)
        self.assertEqual(source.read_bytes(), original)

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
