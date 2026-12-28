# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Observe a rollback from inside independent, software-emulated guests."""

import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import unittest

from test_saved_session import LAUNCHER, boot_sector


class SnapshotSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for tool in ("as", "ld", "qemu-system-x86_64"):
            if not shutil.which(tool):
                raise unittest.SkipTest(f"Missing {tool}")
        reply = subprocess.run([LAUNCHER, "--json", "status"], capture_output=True, timeout=15)
        status = json.loads(reply.stdout)
        if not (status["nil_sdk"] or status.get("native_planner")):
            raise unittest.SkipTest("Set NIL_SDK or FISSION_LAUNCHER for live guest tests")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        self.env = dict(os.environ, TMPDIR=str(self.scratch))
        self.raw = self.base / "guest.img"
        self.raw.write_bytes(boot_sector(self.base).ljust(1024 ** 2, b"\0"))
        self.machine = self.base / "Original.fission"
        self.backup = self.base / "Before first boot.fission-snapshot"
        self.copy = self.base / "Recovered.fission"

    def invoke(self, *args, refused=False):
        result = subprocess.run([LAUNCHER, "--json", *args], cwd=self.base, env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=60, text=True)
        self.assertEqual(result.returncode, 1 if refused else 0, (result.stdout, result.stderr))
        if refused:
            self.assertEqual(result.stdout, "")
            return result.stderr
        self.assertEqual(list(self.scratch.iterdir()), [])
        return [json.loads(row) for row in result.stdout.splitlines()]

    def boot(self, path, event):
        rows = self.invoke("verify", path, "--accel", "tcg", "--settle", "0", "--expect-event", event)
        self.assertTrue(rows[0]["persistent"])
        self.assertEqual([row["observed"] for row in rows if row["event"] == "serial"], [event])
        self.assertEqual(rows[-1]["state"], "stopped")

    def recover(self, source, kind, disk):
        self.invoke("create", source, self.machine)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        source.unlink()
        expected = dict(media=kind, capacity=1024 ** 2, sha256=digest)
        self.assertEqual(self.invoke("snapshot", self.machine / "machine.fission", self.backup),
                         [dict(event="snapshot", **expected)])
        # Only a guest that sees an empty second sector writes it and reports
        # fixture.saved. A later boot sees the guest's own copy of sector one.
        self.boot(self.machine, "fixture.saved")
        self.boot(self.machine, "fixture.restored")
        shutil.rmtree(self.machine)
        marker = self.backup / "snapshot.fission"
        self.assertEqual(self.invoke("check-snapshot", marker), [dict(event="checked", **expected)])
        backup = marker if kind == "raw" else self.backup
        self.assertEqual(self.invoke("restore", backup, self.copy), [dict(event="restored", **expected)])
        self.assertEqual(hashlib.sha256((self.copy / disk).read_bytes()).hexdigest(), digest)
        self.boot(self.copy, "fixture.saved")
        self.assertEqual(hashlib.sha256((self.backup / disk).read_bytes()).hexdigest(), digest)
        shutil.rmtree(self.backup)
        self.boot(self.copy, "fixture.restored")

    def test_raw_recovery_rewinds_the_guest_disk(self):
        self.recover(self.raw, "raw", "disk.img")

    @unittest.skipUnless(shutil.which("qemu-img"), "Missing qemu-img")
    def test_qcow2_recovery_rewinds_the_guest_disk(self):
        source = self.base / "guest.qcow2"
        subprocess.run(["qemu-img", "convert", "-f", "raw", "-O", "qcow2", self.raw, source],
                       check=True, timeout=15)
        self.raw.unlink()
        self.recover(source, "qcow2", "disk.qcow2")

    def test_live_machine_refuses_an_offline_snapshot(self):
        self.invoke("create", self.raw, self.machine)
        command = [LAUNCHER, "--json", "run", self.machine, "--accel", "tcg", "--expect-event", "fixture.saved"]
        with subprocess.Popen(command, cwd=self.base, env=self.env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as guest:
            try:
                for event in ("plan", "start", "serial"):
                    self.assertTrue(select.select([guest.stdout], [], [], 60)[0], event)
                    self.assertEqual(json.loads(guest.stdout.readline())["event"], event)
                self.assertIn("already in use", self.invoke("snapshot", self.machine, self.backup, refused=True))
                self.assertFalse(self.backup.exists())
            finally:
                output, error = guest.communicate(b"shutdown\n", timeout=30)
            self.assertEqual(guest.returncode, 0, error)
            self.assertEqual(json.loads(output)["state"], "stopped")
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_modified_snapshot_cannot_publish_a_machine(self):
        self.invoke("create", self.raw, self.machine)
        self.invoke("snapshot", self.machine, self.backup)
        with (self.backup / "disk.img").open("r+b") as disk:
            disk.seek(4096)
            disk.write(b"changed")
        before = set(self.base.iterdir())
        self.assertIn("checksum", self.invoke("check-snapshot", self.backup, refused=True).lower())
        message = self.invoke("restore", self.backup / "snapshot.fission", self.copy, refused=True)
        self.assertIn("checksum", message.lower())
        self.assertFalse(self.copy.exists())
        self.assertEqual(set(self.base.iterdir()), before)
        self.assertEqual(list(self.scratch.iterdir()), [])
