# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the boundary between proposals, operator input and QMP dispatch."""

from contextlib import redirect_stderr
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from desk import Desk, Lines, REVIEW_MS, channel_open, request_pipe
from provider import Session


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.clock = 1000
        self.live = True
        self.connected = True
        self.state = "running"
        self.sent = []
        self.emit = Mock()
        guest = Session.__new__(Session)
        guest.process = Mock()
        guest.process.poll.return_value = None
        guest.planner = self.plan
        guest.monitor = Mock()
        guest.monitor.execute.side_effect = self.execute
        self.desk = Desk(guest, [], True, self.emit, lambda: self.live, lambda: self.connected)
        self.desk.state = self.state
        clock = patch("desk.now_ms", lambda: self.clock)
        clock.start()
        self.addCleanup(clock.stop)
        worker = patch("desk.authorize", return_value=True)
        self.worker = worker.start()
        self.addCleanup(worker.stop)

    def plan(self, verb, before, action):
        self.assertEqual((verb, before), ("transition", self.state))
        return {"expected": {"pause": "paused", "resume": "running",
                             "status": before, "shutdown": "stopped"}[action]}

    def execute(self, command):
        if command == "query-status":
            return {"status": self.state}
        self.sent.append(command)
        self.state = {"stop": "paused", "cont": "running"}[command]

    def press(self, button):
        self.desk.input(f"{self.desk.revision} {button}".encode())

    def proposal(self, command):
        self.desk.request(command)
        self.clock += 500

    def test_request_text_cannot_select_a_target_or_approve_an_action(self):
        for bad in (b"start", b"pause guest-2", b"allow", b"2 allow", b"shutdown ",
                    b"screen", b"status\r", b"STATUS", b"\x00status"):
            self.desk.request(bad)
            self.assertIsNone(self.desk.review)
            self.emit.assert_called_with("denied")
        self.assertEqual(self.sent, [])
        self.worker.assert_not_called()

    def test_approval_is_bound_to_the_painted_revision_and_spent_once(self):
        self.proposal(b"pause")
        approved = f"{self.desk.revision} allow".encode()
        self.desk.input(approved)
        self.emit.assert_called_once_with("completed", action="pause")
        self.assertEqual(self.sent, ["stop"])
        self.assertEqual(self.desk.generation, 2)
        self.proposal(b"resume")
        self.desk.input(approved)
        self.assertEqual(self.sent, ["stop"])
        self.press("deny")
        self.worker.assert_called_once()
        self.emit.assert_called_with("denied")
        self.assertEqual(self.state, "paused")

    def test_double_click_and_old_operator_commands_are_ignored(self):
        self.desk.request(b"shutdown")
        self.press("allow")
        self.assertIsNotNone(self.desk.review)
        self.press("deny")
        self.press("end")
        self.assertEqual(self.desk.review.subject[1], "person")
        self.clock += 500
        self.desk.input(b"1 allow")
        self.press("deny")
        self.assertEqual(self.sent, [])
        self.worker.assert_not_called()

    def test_only_status_receipts_include_private_state(self):
        self.proposal(b"status")
        self.press("allow")
        self.emit.assert_called_once_with("completed", action="status", state="running")
        self.assertEqual(self.desk.generation, 1)
        self.assertEqual(self.worker.call_args.args[2][1], "agent")
        self.press("pause")
        self.assertEqual(self.worker.call_args.args[2][1], "person")
        self.assertEqual(self.sent, ["stop"])
        self.emit.assert_called_once()

    def test_changes_during_planning_block_the_monitor_command(self):
        for change in ("time", "attendance", "pipe", "generation", "session", "target", "state"):
            with self.subTest(change=change):
                self.live = self.connected = True
                self.state = self.desk.state = "running"

                def delayed(*args):
                    plan = self.plan(*args)
                    if change == "time":
                        self.clock += REVIEW_MS
                    elif change == "attendance":
                        self.live = False
                    elif change == "pipe":
                        self.connected = False
                    elif change == "state":
                        self.state = "paused"
                    elif change == "generation":
                        self.desk.generation += 1
                    else:
                        setattr(self.desk, change, "replaced")
                    return plan

                self.desk.guest.planner = delayed
                self.proposal(b"shutdown")
                self.press("allow")
                self.emit.assert_called_with("denied")
                self.assertEqual(self.sent, [])

    def test_unavailable_worker_or_broken_receipt_does_not_end_session(self):
        self.worker.side_effect = RuntimeError("worker unavailable")
        self.emit.side_effect = BrokenPipeError()
        self.proposal(b"shutdown")
        with redirect_stderr(StringIO()):
            self.press("allow")
        self.assertEqual(self.desk.pipe, "closed")
        self.assertEqual(self.desk.state, "running")
        self.assertEqual(self.sent, [])

    def test_changed_provider_state_revokes_displayed_proposal(self):
        self.proposal(b"shutdown")
        self.state = "paused"
        self.desk.observe()
        self.press("allow")
        self.assertIsNone(self.desk.review)
        self.assertEqual(self.desk.generation, 2)
        self.emit.assert_called_once_with("denied")
        self.assertEqual(self.sent, [])
        self.assertEqual(self.worker.call_args.args[1], "status")


class ChannelTests(unittest.TestCase):
    def test_only_an_anonymous_pipe_can_submit_requests(self):
        read, write = os.pipe()
        with os.fdopen(read, "rb") as source, os.fdopen(write, "wb"), patch("sys.stdin", source):
            self.assertTrue(request_pipe())
        with tempfile.TemporaryDirectory() as base:
            fifo = Path(base) / "inbox"
            os.mkfifo(fifo)
            with os.fdopen(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK), "rb") as source, \
                 patch("sys.stdin", source):
                self.assertFalse(request_pipe())

    def test_overlong_lines_remain_discarded_across_reads(self):
        read, write = os.pipe()
        with os.fdopen(read, "rb") as source, os.fdopen(write, "wb", buffering=0) as sink:
            lines = Lines(source)
            sink.write(b"x" * 256 + b"shutdown\nstatus\n")
            self.assertEqual(lines.read(), [])
            self.assertEqual(lines.read(), [b"", b"status"])

    def test_caller_liveness_includes_both_ends_of_the_conversation(self):
        for closing in ("writer", "reader"):
            with self.subTest(closing=closing):
                read, write = os.pipe()
                back, out = os.pipe()
                with os.fdopen(read, "rb") as source, os.fdopen(write, "wb") as writer, \
                     os.fdopen(back, "rb") as reader, os.fdopen(out, "wb") as receipt, \
                     patch("sys.stdin", source), patch("sys.stdout", receipt):
                    self.assertTrue(channel_open())
                    writer.write(b"shutdown\n")
                    writer.flush()
                    (writer if closing == "writer" else reader).close()
                    self.assertFalse(channel_open())


if __name__ == "__main__":
    unittest.main()
