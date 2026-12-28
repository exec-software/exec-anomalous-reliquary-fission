# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""A local key tap has a separate, guarded route to one running guest."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from monitor import CommandError, MonitorError
from provider import Refused, Session


class GuestKeyTests(unittest.TestCase):
    def setUp(self):
        self.guest = Session.__new__(Session)
        self.guest.monitor = Mock()
        self.guest.state = Mock(return_value="running")
        self.guest.planner = Mock(return_value={"expected": "running"})
        self.guard = Mock(return_value=True)
        self.send = self.guest.monitor.execute

    def test_each_tap_sends_one_short_unmodified_key_after_a_fresh_check(self):
        trace = Mock()
        trace.attach_mock(self.guest.state, "state")
        trace.attach_mock(self.guest.planner, "plan")
        trace.attach_mock(self.guard, "guard")
        trace.attach_mock(self.send, "send")
        for key, qcode in (("up", "up"), ("down", "down"), ("left", "left"),
                           ("right", "right"), ("esc", "esc"), ("enter", "ret")):
            with self.subTest(key=key):
                trace.reset_mock()
                self.assertIsNone(self.guest.tap_key(key, guard=self.guard))
                self.assertEqual(trace.mock_calls, [
                    call.state(), call.plan("transition", "running", "guest-key"),
                    call.state(), call.guard("running"),
                    call.send("send-key", {"keys": [{"type": "qcode", "data": qcode}], "hold-time": 50}),
                ])

    def test_only_named_plain_keys_and_a_guard_can_reach_planning(self):
        for key in ("", "ret", "ctrl", "enter ", "up down", "UP", "a", "f12", "up\n",
                    b"up", 1, ["up"], {"type": "number", "data": 1}, None):
            with self.subTest(key=key), self.assertRaises(Refused):
                self.guest.tap_key(key, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.tap_key("enter", guard=None)
        self.guest.state.assert_not_called()
        self.guest.planner.assert_not_called()
        self.guard.assert_not_called()
        self.send.assert_not_called()

    def test_pause_before_or_during_planning_and_a_wrong_prediction_block_dispatch(self):
        self.guest.state.side_effect = ["paused", "running", "paused", "running"]
        for _ in range(2):
            with self.assertRaises(Refused):
                self.guest.tap_key("up", guard=self.guard)
        self.guest.planner.assert_called_once_with("transition", "running", "guest-key")
        self.guest.planner.return_value = {"expected": "paused"}
        with self.assertRaises(Refused):
            self.guest.tap_key("up", guard=self.guard)
        self.guard.assert_not_called()
        self.send.assert_not_called()

    def test_withdrawn_guard_and_general_action_dispatch_cannot_send_keys(self):
        self.guard.return_value = False
        with self.assertRaises(Refused):
            self.guest.tap_key("enter", guard=self.guard)
        self.guard.assert_called_once_with("running")
        with self.assertRaises(Refused):
            self.guest.act("guest-key", "enter")
        self.send.assert_not_called()

    def test_decline_is_recoverable_but_transport_failure_propagates_without_retry(self):
        self.send.side_effect = [CommandError("declined"), MonitorError("disconnected")]
        with self.assertRaises(Refused):
            self.guest.tap_key("left", guard=self.guard)
        self.send.assert_called_once()
        with self.assertRaisesRegex(MonitorError, "disconnected"):
            self.guest.tap_key("right", guard=self.guard)
        self.assertEqual(self.send.call_count, 2)
