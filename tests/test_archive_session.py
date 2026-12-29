# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise portable disk recovery through the source or installed launcher."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_saved_session import LAUNCHER, boot_sector


class ArchiveSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.machine = self.base / "Original.fission"
        self.snapshot = self.base / "Before boot.fission-snapshot"
        self.archive = self.base / "Offsite copy.fission-archive"
        self.recovered = self.base / "Restored guest.fission"
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        self.env = dict(os.environ, TMPDIR=str(self.scratch))
        # The three archive commands must also work on a recovery host
        # with only the launcher and Python available.
        (self.base / "python3").symlink_to(sys.executable)
        self.offline = dict(PATH=str(self.base), HOME=str(self.base), TMPDIR=str(self.scratch),
                            NIL_SDK=str(self.base / "missing"))

    def invoke(self, *args, refused=False):
        env = self.env if args[0] in ("create", "verify") else self.offline
        result = subprocess.run([LAUNCHER, "--json", *args], cwd=self.base, env=env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(result.returncode, 1 if refused else 0, (args, result.stdout, result.stderr))
        if refused:
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)
            return
        return [json.loads(row) for row in result.stdout.splitlines()]

    def boot(self, path, event):
        rows = self.invoke("verify", path, "--accel", "tcg", "--settle", "0", "--expect-event", event)
        self.assertTrue(rows[0]["persistent"])
        self.assertEqual([row["observed"] for row in rows if row["event"] == "serial"], [event])
        self.assertEqual(rows[-1]["state"], "stopped")

    def recover(self, kind, disk):
        for tool in ("as", "ld", "qemu-system-x86_64"):
            if not shutil.which(tool):
                self.skipTest(f"Missing {tool}")
        reply = subprocess.run([LAUNCHER, "--json", "status"], capture_output=True, timeout=15)
        status = json.loads(reply.stdout)
        if not (status["nil_sdk"] or status.get("native_planner")):
            self.skipTest("Set NIL_SDK or FISSION_LAUNCHER for live guest tests")
        source = self.base / "guest.img"
        source.write_bytes(boot_sector(self.base).ljust(1024 ** 2, b"\0"))
        if kind == "qcow2":
            converted = self.base / "guest.qcow2"
            subprocess.run(["qemu-img", "convert", "-f", "raw", "-O", "qcow2", source, converted],
                           check=True, timeout=15)
            source.unlink()
            source = converted
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        self.invoke("create", source, self.machine)
        source.unlink()
        if kind == "raw":
            result = self.invoke("archive", self.machine, self.archive)
        else:
            self.invoke("snapshot", self.machine, self.snapshot)
            result = self.invoke("archive", self.snapshot, self.archive, "--allow-shared")
            shutil.rmtree(self.snapshot)
        original = self.archive.read_bytes()
        expected = dict(media=kind, capacity=1024 ** 2, sha256=digest, archive_bytes=len(original))
        self.assertEqual(result, [dict(event="archived", **expected)])

        # Booting the original writes its second sector. Recovery must
        # still see the disk from before that boot, even on another path.
        self.boot(self.machine, "fixture.saved")
        shutil.rmtree(self.machine)
        moved = self.archive.rename(self.base / "Moved.fission-archive")
        self.assertEqual(self.invoke("check-archive", moved), [dict(event="checked", **expected)])
        self.assertEqual(self.invoke("restore-archive", moved, self.recovered), [dict(event="restored", **expected)])
        self.assertEqual(hashlib.sha256((self.recovered / disk).read_bytes()).hexdigest(), digest)
        self.boot(self.recovered, "fixture.saved")
        self.assertEqual(moved.read_bytes(), original)
        moved.unlink()
        self.boot(self.recovered, "fixture.restored")

    def test_raw_machine_archive_restores_an_independent_guest(self):
        self.recover("raw", "disk.img")

    @unittest.skipUnless(shutil.which("qemu-img"), "Missing qemu-img")
    def test_qcow2_snapshot_archive_restores_an_independent_guest(self):
        self.recover("qcow2", "disk.qcow2")

    def offline_machine(self):
        # A powered-off machine may contain a blank, unbootable raw disk.
        self.machine.mkdir(mode=0o700)
        marker = self.machine / "machine.fission"
        marker.write_text("fission.machine.v1 raw 4096\n", encoding="ascii")
        marker.chmod(0o600)
        disk = self.machine / "disk.img"
        disk.write_bytes(bytes(4096))
        disk.chmod(0o600)

    def test_changed_archive_blocks_check_and_restore_without_publication(self):
        self.offline_machine()
        self.invoke("archive", self.machine, self.archive)
        data = bytearray(self.archive.read_bytes())
        data[len(data) // 2] ^= 1
        self.archive.write_bytes(data)
        before = set(self.base.iterdir())
        self.invoke("check-archive", self.archive, refused=True)
        self.invoke("restore-archive", self.archive, self.recovered, refused=True)
        self.assertEqual(set(self.base.iterdir()), before)
        self.assertEqual(self.archive.read_bytes(), data)

    def test_unusable_destinations_leave_existing_files_and_machines_intact(self):
        self.offline_machine()
        self.invoke("archive", self.machine, self.archive)
        before = set(self.base.iterdir())
        data = self.archive.read_bytes()
        self.invoke("archive", self.machine, self.archive, refused=True)
        self.invoke("archive", self.machine, self.base / "Wrong.img", refused=True)
        self.invoke("restore-archive", self.archive, self.machine, refused=True)
        self.invoke("restore-archive", self.archive, self.snapshot, refused=True)
        self.assertEqual(set(self.base.iterdir()), before)
        self.assertEqual(self.archive.read_bytes(), data)
        self.assertEqual((self.machine / "disk.img").read_bytes(), bytes(4096))
