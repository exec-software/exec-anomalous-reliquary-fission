# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check each durable prefix and refuse unsafe or inconsistent review files."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from history import LIMIT, read_history, recording


class HistoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.path = self.base / "Private reviews"

    def test_only_complete_steps_are_reported(self):
        tag = "a" * 32
        with recording(self.path, "local") as writer:
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
            self.assertEqual(read_history(self.path).entries, [])
            writer.review(3, "shutdown")
            for event, decision, outcome, recorded in (
                    (None, "pending", "none", None), ("allowed", "allowed", "unconfirmed", None),
                    ("receipt " + tag, "allowed", "unconfirmed", tag), ("requested", "allowed", "requested", tag)):
                if event:
                    writer.event(event)
                row, = read_history(self.path).entries
                self.assertEqual((row.action, row.generation, row.decision, row.outcome, row.tag),
                                 ("shutdown", 3, decision, outcome, recorded))
        result = read_history(self.path)
        self.assertNotIn(tag, result.panel())
        self.assertTrue(result.panel().endswith("|3|shutdown|allowed|requested"))
        self.assertEqual(result.guest, writer.history.guest)

    def test_no_file_without_opt_in_and_no_overwrite(self):
        with recording(None, "pipe") as writer:
            self.assertIsNone(writer)
        self.assertEqual(list(self.base.iterdir()), [])
        self.path.write_bytes(b"keep this")
        with self.assertRaises(FileExistsError), recording(self.path, "pipe"):
            self.fail()
        self.assertEqual(self.path.read_bytes(), b"keep this")

    def test_navigation_records_only_the_exact_pipe_action_and_result(self):
        with recording(self.path, "pipe") as writer:
            for index, key in enumerate(("up", "down", "left", "right", "esc", "enter")):
                writer.review(1, "key-" + key)
                writer.event("allowed")
                writer.event("receipt " + str(index) * 32)
                writer.event("completed")
            with self.assertRaises(ValueError):
                writer.review(1, "key-a")
        panel = read_history(self.path).panel()
        self.assertTrue(panel.endswith("|1|key-enter|allowed|completed"))
        self.assertNotIn("5" * 32, panel)
        self.path.write_bytes(self.path.read_bytes().replace(b" pipe\n", b" local\n"))
        with self.assertRaises(ValueError):
            read_history(self.path)

    def test_private_directory_and_file_cannot_be_links(self):
        other = self.base / "other"
        self.base.chmod(0o755)
        with self.assertRaises(ValueError), recording(self.path, "local"):
            self.fail()
        self.base.chmod(0o700)
        other.symlink_to(self.base)
        with self.assertRaises(OSError), recording(other / "record", "pipe"):
            self.fail()
        with recording(self.path, "pipe") as writer:
            writer.review(1, "status")
            self.path.chmod(0o644)
            with self.assertRaises(ValueError):
                read_history(self.path)
            self.path.chmod(0o600)
            link = self.base / "linked"
            os.link(self.path, link)
            with self.assertRaises(ValueError):
                read_history(self.path)
            link.unlink()
            self.path.rename(link)
            self.path.symlink_to(link)
            with self.assertRaises(ValueError):
                read_history(self.path)
            with self.assertRaises(ValueError):
                writer.event("denied")
            self.assertEqual(read_history(link).entries[0].decision, "pending")

    def test_refuse_invalid_transitions_truncation_and_duplicate_tags(self):
        with recording(self.path, "pipe"):
            pass
        header = self.path.read_bytes()
        review = b"review 2026-12-27 12:30:04 2 pause\n"
        receipt = b"receipt " + b"a" * 32 + b"\n"
        approved = review + b"allowed\n" + receipt
        for events in (b"invalid\n", review + b"denied", review + b"denied\nallowed\n",
                       review + b"allowed\ncompleted\n", review + receipt, review * 2,
                       review.replace(b"12-27", b"02-30"), review.replace(b"pause", b"status guest"),
                       approved + b"requested\n", approved + b"completed\n" + approved,
                       approved + b"blocked\n" + review.replace(b" 2 ", b" 1 "),
                       b"x" * 65536 + b"\n", b"\x00\n", b"\xff\n"):
            self.path.write_bytes(header + events)
            with self.subTest(events=events[:60]), self.assertRaises(ValueError):
                read_history(self.path)

    def test_maximum_review_count_and_offline_cli(self):
        with recording(self.path, "local") as writer:
            for generation in range(1, LIMIT + 1):
                writer.review(generation, "pause")
                writer.event("denied")
            with self.assertRaises(ValueError):
                writer.review(LIMIT + 1, "pause")
        env = {"PATH": str(self.base)}
        # Give the launcher Python only, with no SDK, graphical session or QEMU.
        (self.base / "python3").symlink_to(sys.executable)
        process = subprocess.run([ROOT / "fission", "--json", "history", self.path], env=env,
                                 capture_output=True, check=True, timeout=10)
        rows = json.loads(process.stdout)["entries"]
        self.assertEqual(len(rows), LIMIT)
        self.assertEqual(rows[-1]["generation"], LIMIT)

    def test_recording_needs_an_explicit_assistant(self):
        for args in (["open"], ["desk", "absent.img"], ["cards", "open", "store"]):
            result = subprocess.run([ROOT / "fission", *args, "--record", self.path],
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"--record requires", result.stderr)
            self.assertFalse(self.path.exists())
