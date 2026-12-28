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

    def test_typing_maps_only_physical_keys_and_pairs_down_with_up(self):
        expected = {ord(c): c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
        expected.update(zip(map(ord, "\b\t\r `-=[]\\;',./"), (
            "backspace", "tab", "ret", "spc", "grave_accent", "minus", "equal", "bracket_left",
            "bracket_right", "backslash", "semicolon", "apostrophe", "comma", "dot", "slash",
        ), strict=True))
        expected.update({1073741903: "right", 1073741904: "left", 1073741905: "down", 1073741906: "up"})
        for keycode, code in expected.items():
            with self.subTest(keycode=keycode):
                self.send.reset_mock()
                self.guest.type_key(keycode, False, guard=self.guard)
                self.send.assert_called_once_with("input-send-event", {"events": [
                    {"type": "key", "data": {"key": {"type": "qcode", "data": code}, "down": down}}
                    for down in (True, False)
                ]})

    def test_shift_is_pressed_and_released_in_the_same_checked_command(self):
        trace = Mock()
        trace.attach_mock(self.guest.state, "state")
        trace.attach_mock(self.guest.planner, "plan")
        trace.attach_mock(self.guard, "guard")
        trace.attach_mock(self.send, "send")
        self.guest.type_key(ord("a"), True, guard=self.guard)
        self.assertEqual(trace.mock_calls, [
            call.state(), call.plan("transition", "running", "guest-type"),
            call.state(), call.guard("running"),
            call.send("input-send-event", {"events": [
                {"type": "key", "data": {"key": {"type": "qcode", "data": code}, "down": down}}
                for code, down in (("shift", True), ("a", True), ("a", False), ("shift", False))
            ]}),
        ])

    def test_typing_rejects_escape_modifiers_text_and_noncanonical_values(self):
        for key in (27, 0, 10, 127, 65, 33, 1073742048, 1073742049, 1073742050, 1073742051,
                    1073741882, 97.0, True, None, "a", "ret", "a b", b"a", [97], {"key": 97}):
            with self.subTest(key=key), self.assertRaises(Refused):
                self.guest.type_key(key, False, guard=self.guard)
        for shift in (1, 0, "true", "ctrl", None):
            with self.subTest(shift=shift), self.assertRaises(Refused):
                self.guest.type_key(97, shift, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.type_key(97, False, guard=None)
        self.guest.state.assert_not_called()
        self.guest.planner.assert_not_called()
        self.send.assert_not_called()

    def test_typing_refuses_paused_changed_unattended_and_general_requests(self):
        self.guest.state.side_effect = ["paused", "running", "paused"]
        for _ in range(2):
            with self.assertRaises(Refused):
                self.guest.type_key(97, True, guard=self.guard)
        self.guest.planner.assert_called_once_with("transition", "running", "guest-type")
        self.guest.state.side_effect = None
        self.guest.planner.return_value = {"expected": "paused"}
        with self.assertRaises(Refused):
            self.guest.type_key(97, True, guard=self.guard)
        self.guard.assert_not_called()
        self.guest.planner.return_value = {"expected": "running"}
        for value in (False, 1):
            self.guard.return_value = value
            with self.assertRaises(Refused):
                self.guest.type_key(97, True, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.act("guest-type", 97)
        self.send.assert_not_called()

    def test_typed_key_refusal_and_monitor_loss_never_retry_an_event(self):
        self.send.side_effect = [CommandError("declined"), MonitorError("disconnected")]
        with self.assertRaises(Refused):
            self.guest.type_key(97, True, guard=self.guard)
        self.send.assert_called_once()
        with self.assertRaisesRegex(MonitorError, "disconnected"):
            self.guest.type_key(97, False, guard=self.guard)
        self.assertEqual(self.send.call_count, 2)
