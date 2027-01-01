# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""End-to-end tests with a generated, throwaway BIOS disk and software emulation."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = Path(os.environ.get("FISSION_LAUNCHER", ROOT / "fission")).resolve()
HALT = dict(schema=1, event="kernel.exception", level="fatal", disposition="halted", origin="kernel",
            vector=13, kind="general_protection_fault", detail="private guest detail")
READY = dict(schema=1, event="bootstrap_shell.ready")


def serial_image(template, *events):
    """Replace only the COM1 string in a throwaway copy of tests/guest.s."""
    start = template.index(b'{"schema":1,"event":"fixture.written"}\n\0', 0, 510)
    payload = b"".join(json.dumps(event).encode("ascii") + b"\n" for event in events) + b"\0"
    if start + len(payload) > 510:
        raise ValueError("Guest messages exceed the boot sector.")
    return template[:start] + payload + template[start + len(payload):]


class GuestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for tool in ("as", "ld", "qemu-system-x86_64"):
            if not shutil.which(tool):
                raise unittest.SkipTest(f"Missing {tool}")
        status = subprocess.run([LAUNCHER, "--json", "status"], capture_output=True, check=False)
        fields = json.loads(status.stdout)
        if not (fields["nil_sdk"] or fields.get("native_planner")):
            raise unittest.SkipTest("Set NIL_SDK to run the real guest tests")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.disk = self.base / "guest with spaces,format=invalid.img"
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        obj = self.base / "guest.o"
        subprocess.run(["as", "--32", ROOT / "tests/guest.s", "-o", obj], check=True)
        subprocess.run(["ld", "-m", "elf_i386", "-Ttext", "0x7c00", "--oformat", "binary",
                        "-o", self.disk, obj], check=True)
        with self.disk.open("ab") as stream:
            stream.truncate(1024 * 1024)
        self.original = self.disk.read_bytes()

    def serial_messages(self, *events):
        self.original = serial_image(self.original, *events)
        self.disk.write_bytes(self.original)

    def invoke(self, *args, commands="", success=True):
        result = subprocess.run(
            [LAUNCHER, "--json", *args], input=commands, cwd=self.base,
            env=dict(os.environ, TMPDIR=str(self.scratch)), timeout=30,
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode == 0, success, (result.stdout, result.stderr))
        self.assertEqual(self.disk.read_bytes(), self.original)
        self.assertEqual(list(self.scratch.iterdir()), [])
        return [json.loads(row) for row in result.stdout.splitlines()], result.stderr

    def test_write_is_discarded_and_state_confirmed(self):
        frame = self.base / "fixture.png"
        rows, _ = self.invoke("verify", self.disk, "--accel", "tcg", "--settle", "0",
                              "--expect-event", "fixture.written", "--capture", frame)
        self.assertEqual([row["event"] for row in rows],
                         ["plan", "start", "serial", "status", "pause", "screen",
                          "resume", "shutdown"])
        self.assertEqual(rows[2]["observed"], "fixture.written")
        self.assertEqual([row["state"] for row in rows if "state" in row],
                         ["running", "running", "paused", "paused", "running", "stopped"])
        self.assertTrue(frame.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_refused_actions_leave_the_guest_paused_and_eof_discards(self):
        rows, _ = self.invoke("run", self.disk, "--accel", "tcg",
                              commands="pause\npause\nmonitor\nscreen\nstatus\nresume\n")
        self.assertEqual([r["event"] for r in rows],
                         ["plan", "start", "pause", "refused", "refused", "refused",
                          "status", "resume", "shutdown"])
        self.assertEqual(rows[6]["state"], "paused")
        self.assertEqual(rows[-1]["state"], "stopped")

    def test_long_commands_are_discarded_through_the_next_newline(self):
        commands = " " * 200 + "shutdown\n" + " " * 9000 + "shutdown\nstatus\nshutdown\n"
        rows, _ = self.invoke("run", self.disk, "--accel", "tcg", commands=commands)
        self.assertEqual([r["event"] for r in rows],
                         ["plan", "start", "refused", "refused", "status", "shutdown"])
        self.assertEqual(rows[4]["state"], "running")

    def test_missing_ready_event_fails_and_cleans_up(self):
        rows, error = self.invoke("verify", self.disk, "--accel", "tcg", "--timeout", "0.5",
                                  "--expect-event", "never.ready", success=False)
        self.assertIn("Timed out", error)
        self.assertEqual([r["event"] for r in rows], ["plan", "start"])

    def test_halted_guest_fails_before_the_serial_timeout(self):
        self.serial_messages(HALT)
        for mode in ("run", "verify"):
            with self.subTest(mode=mode):
                frame = self.base / f"{mode}.png"
                # The outer process deadline is shorter than the event timeout.
                rows, error = self.invoke(mode, self.disk, "--accel", "tcg", "--timeout", "90",
                                          "--expect-event", READY["event"], "--capture", frame,
                                          commands="screen\n", success=False)
                self.assertEqual([r["event"] for r in rows], ["plan", "start"])
                self.assertIn("kernel.exception", error)
                self.assertRegex(error, r"\b13\b")
                self.assertNotIn(HALT["detail"], error)
                self.assertNotIn(HALT["detail"], json.dumps(rows))
                self.assertLess(len(error), 512)
                self.assertFalse(frame.exists())

    def test_halt_after_boot_ready_interrupts_settle_before_capture(self):
        self.serial_messages(dict(READY, event="boot.ready"), HALT)
        frame = self.base / "after-ready.png"
        rows, error = self.invoke("verify", self.disk, "--accel", "tcg", "--settle", "90",
                                  "--expect-event", "boot.ready", "--capture", frame, success=False)
        self.assertEqual([r["event"] for r in rows], ["plan", "start", "serial"])
        self.assertEqual(rows[2]["observed"], "boot.ready")
        self.assertIn("kernel.exception", error)
        self.assertRegex(error, r"\b13\b")
        self.assertNotIn(HALT["detail"], error)
        self.assertFalse(frame.exists())

    def test_explicit_exception_probe_can_observe_the_halt(self):
        self.serial_messages(HALT)
        rows, _ = self.invoke("verify", self.disk, "--accel", "tcg", "--settle", "0",
                              "--expect-event", HALT["event"])
        self.assertEqual(rows[2], {"event": "serial", "observed": HALT["event"]})
        self.assertEqual(rows[-1]["state"], "stopped")

    def test_contained_exception_allows_boot_to_continue(self):
        self.serial_messages(dict(HALT, level="info", origin="user", disposition="contained_test"), READY)
        rows, _ = self.invoke("verify", self.disk, "--accel", "tcg", "--settle", "0",
                              "--expect-event", READY["event"])
        self.assertEqual(rows[2], {"event": "serial", "observed": READY["event"]})
        self.assertEqual(rows[-1]["state"], "stopped")

    def test_refused_before_boot(self):
        rows, error = self.invoke("desk", self.disk, "--stream", "--window", success=False)
        self.assertEqual(rows, [])
        self.assertIn("--stream", error)
        self.assertIn("--window", error)
        rows, error = self.invoke("run", self.disk, "--memory", "16385", success=False)
        self.assertEqual(rows, [])
        self.assertIn("16384", error)
        frame = self.base / "exists.png"
        frame.write_text("keep")
        rows, _ = self.invoke("verify", self.disk, "--capture", frame, success=False)
        self.assertEqual(rows, [])
        self.assertEqual(frame.read_text(), "keep")
