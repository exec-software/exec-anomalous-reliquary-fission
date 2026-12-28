# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Verify saved disk limits and the difference between ACPI and forced power off."""

import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from media import MAX_DISK_BYTES, QCOW_METADATA_BYTES, Media, MediaChanged, open_media
from provider import Refused, Session, _file_limit, launch
from test_media import bios_disk, change_payload, hybrid_disc


class PersistentProviderTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("qemu-system-x86_64"), "Needs QEMU")
    def test_change_during_planning_keeps_guest_in_prelaunch(self):
        plan = dict(profile="anomalous", memory_mib=64, cpus=1, accelerator="tcg")
        with tempfile.TemporaryDirectory() as temp:
            disk = Path(temp) / "machine.img"
            disk.write_bytes(bios_disk() + bytes(512))
            disk.chmod(0o600)
            image = Path(temp) / "source"

            def planner(*args):
                self.assertEqual(args, ("transition", "prelaunch", "start"))
                change_payload(image)
                return {"expected": "running"}

            for installing in (False, True):
                image.write_bytes(hybrid_disc() if installing else disk.read_bytes())
                with self.subTest(installing=installing), open_media(image) as source, disk.open("r+b") as target:
                    saved = Media(target.fileno(), "raw", 1024, persistent=True)
                    with launch(shutil.which("qemu-system-x86_64"), saved if installing else source, plan,
                                planner, cdrom=source if installing else None) as guest:
                        with self.assertRaises(MediaChanged):
                            guest.act("start")
                        self.assertEqual(guest.state(), "prelaunch")
                    self.assertIsNotNone(guest.process.poll())
                    self.assertFalse(guest.scratch.exists())

    def test_file_limits_preserve_the_disposable_ceiling_and_allow_saved_capacity(self):
        gib = 1024**3
        disk = Media(0, "raw", MAX_DISK_BYTES, True)
        qcow = Media(0, "qcow2", MAX_DISK_BYTES, True)
        self.assertEqual(_file_limit(Media(0, "raw", MAX_DISK_BYTES)), 2 * gib)
        with patch("provider.resource.getrlimit", return_value=(resource.RLIM_INFINITY,) * 2):
            self.assertEqual(_file_limit(disk), MAX_DISK_BYTES)
            self.assertEqual(_file_limit(qcow), MAX_DISK_BYTES + QCOW_METADATA_BYTES)
        with patch("provider.resource.getrlimit", return_value=(gib, gib)), self.assertRaises(Refused):
            _file_limit(disk)

    def test_acpi_is_guarded_and_never_sends_a_fallback_quit(self):
        guest = Session.__new__(Session)
        guest.monitor = Mock()
        guest.state = Mock(return_value="running")
        guest.planner = Mock(return_value={"expected": "stopped"})
        guest.persistent = False
        with self.assertRaises(Refused):
            guest.powerdown()
        guest.planner.assert_not_called()
        guest.persistent = True
        guest.state.side_effect = ["paused", "running", "paused"]
        with self.assertRaises(Refused):
            guest.powerdown()
        with self.assertRaises(Refused):
            guest.powerdown()
        guest.state.side_effect = None
        with self.assertRaises(Refused):
            guest.powerdown(guard=lambda _: False)
        guest.monitor.execute.assert_not_called()
        guard = Mock(return_value=True)
        self.assertIsNone(guest.powerdown(guard=guard))
        guest.planner.assert_called_with("transition", "running", "shutdown")
        guard.assert_called_once_with("running")
        guest.monitor.execute.assert_called_once_with("system_powerdown")

    @unittest.skipUnless(all(shutil.which(x) for x in ("as", "ld", "qemu-system-x86_64")),
                         "Needs QEMU and GNU binutils")
    def test_guest_can_ignore_acpi_and_written_sector_survives_exit(self):
        def planner(verb, state, action):
            self.assertEqual(verb, "transition")
            return {"expected": {("prelaunch", "start"): "running",
                                 ("running", "shutdown"): "stopped"}[state, action]}

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            obj = base / "guest.o"
            disk = base / "saved.img"
            subprocess.run(["as", "--32", ROOT / "tests/guest.s", "-o", obj], check=True)
            subprocess.run(["ld", "-m", "elf_i386", "-Ttext", "0x7c00", "--oformat", "binary",
                            "-o", disk, obj], check=True)
            sector = disk.read_bytes()
            disk.chmod(0o600)
            plan = dict(profile="anomalous", memory_mib=64, cpus=1, accelerator="tcg")
            with disk.open("r+b") as stream:
                stream.truncate(1024**2)
                target = Media(stream.fileno(), "raw", 1024**2, persistent=True)
                with launch(shutil.which("qemu-system-x86_64"), target, plan, planner,
                            event="fixture.written") as guest:
                    self.assertTrue(guest.persistent)
                    guest.act("start")
                    guest.wait_for_event(10)
                    guest.powerdown()
                    # The BIOS fixture has no ACPI handler. The VM must remain alive.
                    with self.assertRaises(subprocess.TimeoutExpired):
                        guest.process.wait(timeout=0.2)
                    self.assertEqual(guest.state(), "running")
                    self.assertEqual(guest.act("shutdown"), "stopped")
                self.assertEqual(os.pread(stream.fileno(), 512, 512), sector)
