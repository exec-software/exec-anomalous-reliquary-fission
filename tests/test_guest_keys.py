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

    def test_typing_maps_supported_logical_keycodes_and_pairs_down_with_up(self):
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

    def test_composed_characters_balance_each_stroke_in_one_guarded_packet(self):
        for char, strokes in (
                ("a", ("a",)), ("?", ("+slash",)), ("|", ("+backslash",)),
                ("'", ("apostrophe", "spc")), ('"', ("+apostrophe", "spc")),
                ("^", ("+6", "spc")), ("~", ("+grave_accent", "spc")), ("`", ("grave_accent", "spc")),
                ("É", ("apostrophe", "+e")), ("Ñ", ("+grave_accent", "+n")),
                ("ü", ("+apostrophe", "u")), ("î", ("+6", "i")), ("à", ("grave_accent", "a"))):
            with self.subTest(char=char):
                self.send.reset_mock()
                self.guard.reset_mock()
                self.guest.planner.reset_mock()
                self.guest.type_composed(ord(char), guard=self.guard)
                self.guest.planner.assert_called_once_with("transition", "running", "guest-type")
                self.guard.assert_called_once_with("running")
                events = []
                for stroke in strokes:
                    keys = ["shift", stroke[1:]] if stroke.startswith("+") else [stroke]
                    for down, codes in ((True, keys), (False, reversed(keys))):
                        events.extend({"type": "key", "data": {"key": {"type": "qcode", "data": code},
                                                              "down": down}} for code in codes)
                self.send.assert_called_once_with("input-send-event", {"events": events})

    def test_composed_input_refuses_buffers_controls_and_unsupported_scalars_before_planning(self):
        for value in (True, 233.0, "é", "233", [233], b"abc", 0, 8, 9, 13, 27, 31, 127, 0x301,
                      ord("Ω"), 0xd800, 0x110000, -1, 1073741903):
            with self.subTest(value=value), self.assertRaises(Refused):
                self.guest.type_composed(value, guard=self.guard)
        self.guest.planner.assert_not_called()
        self.guard.assert_not_called()
        self.send.assert_not_called()

    def test_physical_positions_follow_keyboard_rows_including_both_iso_keys(self):
        rows = (
            (range(4, 30), "abcdefghijklmnopqrstuvwxyz"),
            (range(30, 40), "1234567890"),
            ((40, 42, 43, 44), ("ret", "backspace", "tab", "spc")),
            (range(45, 51), ("minus", "equal", "bracket_left", "bracket_right", "backslash", "backslash")),
            (range(51, 57), ("semicolon", "apostrophe", "grave_accent", "comma", "dot", "slash")),
            (range(79, 83), ("right", "left", "down", "up")),
            ((100,), ("less",)),
        )
        for positions, codes in rows:
            for position, code in zip(positions, codes, strict=True):
                with self.subTest(position=position):
                    self.send.reset_mock()
                    self.guest.type_position(position, False, guard=self.guard)
                    self.send.assert_called_once_with("input-send-event", {"events": [
                        {"type": "key", "data": {"key": {"type": "qcode", "data": code}, "down": down}}
                        for down in (True, False)
                    ]})

    def test_physical_position_rejects_escape_modifiers_keypad_and_raw_key_data_before_planning(self):
        forbidden = [*range(4), 41, *range(57, 79), *range(83, 100), *range(101, 256),
                     1073741903, -1, 256, 4.0, True, None, "4", b"4", [4], {"type": "number", "data": 4}]
        for position in forbidden:
            with self.subTest(position=position), self.assertRaises(Refused):
                self.guest.type_position(position, False, guard=self.guard)
        for shift in (1, 0, "true", "ctrl", None):
            with self.subTest(shift=shift), self.assertRaises(Refused):
                self.guest.type_position(4, shift, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.type_position(4, False, guard=None)
        self.guest.state.assert_not_called()
        self.guest.planner.assert_not_called()
        self.guard.assert_not_called()
        self.send.assert_not_called()

    def test_physical_position_requires_an_attended_running_guest_and_no_active_drag(self):
        self.guest._drag = object()
        with self.assertRaises(Refused):
            self.guest.type_position(4, False, guard=self.guard)
        self.guest.planner.assert_not_called()
        self.guest._drag = None
        self.guest.state.side_effect = ["paused", "running", "paused", "running", "running"]
        self.guard.return_value = False
        for _ in range(3):
            with self.assertRaises(Refused):
                self.guest.type_position(4, False, guard=self.guard)
        self.assertEqual(self.guest.planner.call_args_list, [call("transition", "running", "guest-type")] * 2)
        self.guard.assert_called_once_with("running")
        self.send.assert_not_called()

    def test_altgr_wraps_each_printable_position_and_optional_shift_in_one_command(self):
        letters = dict(enumerate("abcdefghijklmnopqrstuvwxyz1234567890", start=4))
        punctuation = dict(enumerate((
            "minus", "equal", "bracket_left", "bracket_right", "backslash", "backslash",
            "semicolon", "apostrophe", "grave_accent", "comma", "dot", "slash",
        ), start=45))
        for position, code in {**letters, **punctuation, 100: "less"}.items():
            for shift in (False, True):
                with self.subTest(position=position, shift=shift):
                    self.send.reset_mock()
                    self.guest.type_altgr(position, shift, guard=self.guard)
                    keys = ["alt_r", "shift", code] if shift else ["alt_r", code]
                    self.send.assert_called_once_with("input-send-event", {"events": [
                        {"type": "key", "data": {"key": {"type": "qcode", "data": name}, "down": down}}
                        for down, order in ((True, keys), (False, reversed(keys))) for name in order
                    ]})

    def test_altgr_rejects_whitespace_navigation_modifiers_and_raw_values_before_planning(self):
        forbidden = [*range(4), *range(40, 45), *range(57, 100), *range(101, 256),
                     -1, 256, 4.0, True, None, "q", "ctrl", "alt_r", b"4", [4], {"type": "number", "data": 4}]
        for key in forbidden:
            with self.subTest(key=key), self.assertRaises(Refused):
                self.guest.type_altgr(key, False, guard=self.guard)
        for shift in (1, 0, "true", "ctrl", None):
            with self.subTest(shift=shift), self.assertRaises(Refused):
                self.guest.type_altgr(20, shift, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.type_altgr(20, False, guard=None)
        self.guest.state.assert_not_called()
        self.guest.planner.assert_not_called()
        self.guard.assert_not_called()
        self.send.assert_not_called()

    def test_altgr_requires_the_typing_plan_and_last_moment_guard_before_any_modifier(self):
        self.guest._drag = object()
        with self.assertRaises(Refused):
            self.guest.type_altgr(20, False, guard=self.guard)
        self.guest._drag = None
        self.guest.planner.side_effect = [{"expected": "paused"}, {"expected": "running"}, {"expected": "running"}]
        self.guest.state.side_effect = ["paused", "running", "running", "paused", "running", "running"]
        self.guard.return_value = False
        for _ in range(4):
            with self.assertRaises(Refused):
                self.guest.type_altgr(20, True, guard=self.guard)
        self.assertEqual(self.guest.planner.call_args_list, [call("transition", "running", "guest-type")] * 3)
        self.guard.assert_called_once_with("running")
        self.send.assert_not_called()

    def test_shift_is_pressed_and_released_in_the_same_checked_command(self):
        trace = Mock()
        trace.attach_mock(self.guest.state, "state")
        trace.attach_mock(self.guest.planner, "plan")
        trace.attach_mock(self.guard, "guard")
        trace.attach_mock(self.send, "send")
        for send, key in ((self.guest.type_key, ord("a")), (self.guest.type_position, 4)):
            with self.subTest(key=key):
                trace.reset_mock()
                send(key, True, guard=self.guard)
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
        for send, key in ((self.guest.type_key, 97), (self.guest.type_position, 100), (self.guest.type_altgr, 20)):
            with self.subTest(key=key):
                self.send.reset_mock()
                self.send.side_effect = [CommandError("declined"), MonitorError("disconnected")]
                with self.assertRaises(Refused):
                    send(key, True, guard=self.guard)
                self.send.assert_called_once()
                with self.assertRaisesRegex(MonitorError, "disconnected"):
                    send(key, False, guard=self.guard)
                self.assertEqual(self.send.call_count, 2)
