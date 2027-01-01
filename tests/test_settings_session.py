# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check machine defaults across independent CLI calls and a live QEMU child."""

import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import unittest

from test_saved_session import LAUNCHER, boot_sector


class SettingsSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for tool in ("as", "ld"):
            if not shutil.which(tool):
                raise unittest.SkipTest(f"Missing {tool}")
        reply = subprocess.run([LAUNCHER, "--json", "status"], capture_output=True, timeout=15)
        status = json.loads(reply.stdout)
        if not status.get("native_planner"):
            if not (status["nil_sdk"] and os.getenv("NIL_SDK") and os.getenv("DIMENSION_ROOT")):
                raise unittest.SkipTest("Set NIL_SDK and DIMENSION_ROOT or use a packaged FISSION_LAUNCHER")
        cls.auto = "kvm" if status["kvm"] else "tcg"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        self.env = dict(os.environ, TMPDIR=str(self.scratch))
        self.machine = self.base / "Lab machine.fission"
        self.entry = self.machine / "machine.fission"
        image = self.base / "fixture.img"
        image.write_bytes(boot_sector(self.base).ljust(1024 ** 2, b"\0"))
        self.invoke("create", image, self.machine)
        image.unlink()

    def invoke(self, *args, refused=False):
        result = subprocess.run([LAUNCHER, "--json", *args], cwd=self.base, env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=120, text=True)
        if refused:
            self.assertIn(result.returncode, (1, 2), (result.stdout, result.stderr))
            self.assertEqual(result.stdout, "")
            return result.stderr
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertEqual(list(self.scratch.iterdir()), [])
        return [json.loads(line) for line in result.stdout.splitlines()]

    def settings(self, path, *options):
        row, = self.invoke("configure", path, *options)
        self.assertEqual(row["event"], "settings")
        return (row["customized"], row["memory_mib"], row["cpus"], row["preference"], row["accelerator"])

    @unittest.skipUnless(shutil.which("qemu-system-x86_64"), "Missing QEMU")
    def test_saved_resources_reach_qemu_and_stay_locked_until_shutdown(self):
        expected = (True, 320, 2, "tcg", "tcg")
        self.assertEqual(self.settings(self.entry, "--memory", "320", "--cpus", "2", "--accel", "tcg"), expected)
        command = [LAUNCHER, "--json", "run", self.machine, "--expect-event", "fixture.saved"]
        with subprocess.Popen(command, cwd=self.base, env=self.env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as guest:
            try:
                for event in ("plan", "start", "serial"):
                    self.assertTrue(select.select([guest.stdout], [], [], 120)[0], event)
                    row = json.loads(guest.stdout.readline())
                    self.assertEqual(row["event"], event)
                self.assertEqual(row["observed"], "fixture.saved")
                # Check the running provider independently of the planner's JSON.
                child, = Path(f"/proc/{guest.pid}/task/{guest.pid}/children").read_text().split()
                argv = Path(f"/proc/{child}/cmdline").read_bytes().split(b"\0")
                for flag, value in ((b"-m", b"320"), (b"-smp", b"2"), (b"-accel", b"tcg")):
                    self.assertEqual(argv[argv.index(flag) + 1], value)
                error = self.invoke("configure", self.entry, "--reset", refused=True)
                self.assertIn("already in use", error)
            finally:
                output, error = guest.communicate(b"shutdown\n", timeout=30)
            self.assertEqual(guest.returncode, 0, error)
            self.assertEqual(json.loads(output)["state"], "stopped")

        rows = self.invoke("verify", self.entry, "--memory", "auto", "--settle", "0",
                           "--expect-event", "fixture.restored")
        self.assertEqual((rows[0]["memory_mib"], rows[0]["cpus"], rows[0]["accelerator"]), (256, 2, "tcg"))
        self.assertEqual(rows[-1]["state"], "stopped")
        self.assertEqual(self.settings(self.machine), expected)

    def test_workstation_limits_persist_across_launch_plans(self):
        expected = (True, 16384, 8, "auto", self.auto)
        self.assertEqual(self.settings(self.entry, "--memory", "16384", "--cpus", "8"), expected)
        self.invoke("configure", self.machine, "--memory", "16385", refused=True)
        self.assertEqual(self.settings(self.machine), expected)
        plan, = self.invoke("inspect", self.machine)
        self.assertEqual((plan["memory_mib"], plan["cpus"]), (16384, 8))

    def test_partial_updates_overrides_reset_and_disk_only_recovery(self):
        defaults = (False, 256, 1, "auto", self.auto)
        self.assertEqual(self.settings(self.machine), defaults)
        self.assertEqual(self.settings(self.machine, "--memory", "384", "--accel", "tcg"),
                         (True, 384, 1, "tcg", "tcg"))
        expected = (True, 384, 3, "tcg", "tcg")
        self.assertEqual(self.settings(self.entry, "--cpus", "3"), expected)
        plan, = self.invoke("inspect", self.machine, "--cpus", "1", "--accel", "auto")
        self.assertEqual((plan["memory_mib"], plan["cpus"], plan["accelerator"]), (384, 1, self.auto))

        def contents():
            return {p.relative_to(self.machine): p.read_bytes() for p in self.machine.rglob("*") if p.is_file()}

        before = contents()
        self.invoke("configure", self.machine, "--memory", "128", "--cpus", "9", refused=True)
        self.assertEqual(contents(), before)
        self.assertEqual(self.settings(self.machine), expected)

        snapshot = self.base / "Backup.fission-snapshot"
        recovered = self.base / "Recovered.fission"
        self.invoke("snapshot", self.machine, snapshot)
        self.assertEqual({p.name for p in snapshot.iterdir()}, {"snapshot.fission", "disk.img"})
        self.invoke("restore", snapshot, recovered)
        self.assertEqual(self.settings(recovered), defaults)
        self.assertEqual(self.settings(self.machine, "--reset"), defaults)
        self.assertEqual(self.settings(self.entry), defaults)
