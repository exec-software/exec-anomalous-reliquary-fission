# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Only guarded relative strokes, clicks, drags and notches reach the monitor."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from monitor import CommandError, MonitorError
from provider import Refused, Session


MICE = [{"current": True, "absolute": False}]


def button_event(button, down):
    return call.send("input-send-event", {"events": [
        {"type": "btn", "data": {"button": button, "down": down}},
    ]})


class PointerProviderTests(unittest.TestCase):
    def setUp(self):
        self.guest = Session.__new__(Session)
        self.guest.incarnation = "original"
        self.guest.process = Mock()
        self.guest.monitor = Mock()
        self.trace = Mock()
        self.guest.state = self.trace.state
        self.guest.state.return_value = "running"
        self.guest.planner = self.trace.plan
        self.guest.planner.return_value = {"expected": "running"}
        self.send = self.guest.monitor.execute = self.trace.send
        self.send.return_value = MICE
        self.guard = self.trace.guard
        self.guard.return_value = True

    def test_relative_stroke_checks_pointer_state_and_guard_after_planning(self):
        for dx, dy in ((-500, 500), (500, -500), (1, 0), (0, -1)):
            with self.subTest(dx=dx, dy=dy):
                self.trace.reset_mock()
                self.guest.move_pointer(dx, dy, guard=self.guard)
                self.assertEqual(self.trace.mock_calls, [
                    call.state(), call.plan("transition", "running", "guest-move"),
                    call.send("query-mice"), call.state(), call.guard("running"),
                    call.send("input-send-event", {"events": [
                        {"type": "rel", "data": {"axis": "x", "value": dx}},
                        {"type": "rel", "data": {"axis": "y", "value": dy}},
                    ]}),
                ])

    def test_each_press_has_an_immediate_separate_release_even_if_the_guard_expires(self):
        for button in ("left", "right"):
            with self.subTest(button=button):
                self.trace.reset_mock()
                self.guard.side_effect = [True, False]
                self.guest.click_pointer(button, guard=self.guard)
                self.assertEqual(self.trace.mock_calls, [
                    call.state(), call.plan("transition", "running", "guest-click"),
                    call.send("query-mice"), call.state(), call.guard("running"),
                    button_event(button, True), button_event(button, False),
                ])

    def test_drag_rechecks_the_pointer_then_completes_in_three_syncs(self):
        for dx, dy in ((254, -254), (-254, 254), (0, 1), (-1, 0)):
            with self.subTest(dx=dx, dy=dy):
                self.trace.reset_mock()
                self.guard.side_effect = [True, False]
                self.guest.drag_pointer(dx, dy, guard=self.guard)
                self.assertEqual(self.trace.mock_calls, [
                    call.state(), call.plan("transition", "running", "guest-drag"),
                    call.send("query-mice"), call.state(), call.guard("running"),
                    button_event("left", True),
                    call.send("input-send-event", {"events": [
                        {"type": "rel", "data": {"axis": "x", "value": dx}},
                        {"type": "rel", "data": {"axis": "y", "value": dy}},
                    ]}),
                    button_event("left", False),
                ])

    def test_drag_reserves_two_packets_for_button_edges_before_planning(self):
        for value in (-255, 255, 500, True, False, None, 1.0, "1", b"1", []):
            for dx, dy in ((value, 1), (1, value)):
                with self.subTest(dx=dx, dy=dy), self.assertRaises(Refused):
                    self.guest.drag_pointer(dx, dy, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.drag_pointer(0, 0, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.drag_pointer(1, 1, guard=None)
        self.assertFalse(self.trace.mock_calls)

    def test_drag_needs_an_approved_plan_a_relative_mouse_and_a_fresh_guest(self):
        self.guest.planner.return_value = {"expected": "paused"}
        with self.assertRaises(Refused):
            self.guest.drag_pointer(1, 2, guard=self.guard)
        self.send.assert_not_called()
        self.guest.planner.return_value = {"expected": "running"}
        self.send.side_effect = [[{"current": True, "absolute": True}], MICE, MICE]
        self.guest.state.side_effect = ["running", "running", "paused", "running", "running"]
        self.guard.return_value = False
        for _ in range(3):
            with self.assertRaises(Refused):
                self.guest.drag_pointer(1, 2, guard=self.guard)
        self.assertEqual(self.send.mock_calls, [call("query-mice")] * 3)
        self.guard.assert_called_once_with("running")

    def test_drag_refusal_releases_only_after_confirmed_press(self):
        self.send.side_effect = [MICE, CommandError("no press")]
        with self.assertRaises(Refused):
            self.guest.drag_pointer(1, 2, guard=self.guard)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.trace.mock_calls[-1], button_event("left", True))
        self.send.reset_mock()
        self.send.side_effect = [MICE, {}, CommandError("no motion"), {}]
        with self.assertRaises(Refused):
            self.guest.drag_pointer(1, 2, guard=self.guard)
        self.assertEqual(self.send.call_count, 4)
        self.assertEqual(self.trace.mock_calls[-1], button_event("left", False))

    def test_drag_never_reuses_a_lost_monitor_or_continues_after_uncertain_release(self):
        for commands in ([MICE, MonitorError("lost press")],
                         [MICE, {}, MonitorError("lost movement")],
                         [MICE, {}, {}, MonitorError("lost release")],
                         [MICE, {}, {}, CommandError("no release")],
                         [MICE, {}, CommandError("no motion"), CommandError("no release")]):
            with self.subTest(commands=commands):
                self.send.reset_mock()
                self.send.side_effect = commands
                with self.assertRaises(MonitorError) as failure:
                    self.guest.drag_pointer(1, 2, guard=self.guard)
                self.assertNotIsInstance(failure.exception, CommandError)
                self.assertEqual(self.send.call_count, len(commands))

    def test_live_drag_replans_each_movement_but_presses_and_releases_only_once(self):
        self.guard.side_effect = [True, True, False]
        drag = self.guest.begin_drag(254, -254, guard=self.guard)
        drag.move(-229, 161, guard=self.guard)
        drag.release()
        drag.release()
        with self.assertRaises(Refused):
            drag.move(1, 0, guard=self.guard)
        checks = [
            call.state(), call.plan("transition", "running", "guest-live-drag"),
            call.send("query-mice"), call.state(), call.guard("running"),
        ]
        self.assertEqual(self.trace.mock_calls, [
            *checks, button_event("left", True),
            call.send("input-send-event", {"events": [
                {"type": "rel", "data": {"axis": "x", "value": 254}},
                {"type": "rel", "data": {"axis": "y", "value": -254}},
            ]}),
            *checks,
            call.send("input-send-event", {"events": [
                {"type": "rel", "data": {"axis": "x", "value": -229}},
                {"type": "rel", "data": {"axis": "y", "value": 161}},
            ]}),
            button_event("left", False),
        ])

    def test_live_drag_requires_a_bounded_nonzero_first_and_subsequent_stroke(self):
        for dx, dy in ((0, 0), (255, 0), (0, -255), (True, 1), (1, 1.0), ("1", None)):
            with self.subTest(dx=dx, dy=dy):
                self.trace.reset_mock()
                with self.assertRaises(Refused):
                    self.guest.begin_drag(dx, dy, guard=self.guard)
                self.assertFalse(self.trace.mock_calls)
                drag = self.guest.begin_drag(1, 0, guard=self.guard)
                self.trace.reset_mock()
                with self.assertRaises(Refused):
                    drag.move(dx, dy, guard=self.guard)
                drag.release()
                self.assertEqual(self.trace.mock_calls, [button_event("left", False)])

    def test_other_gestures_and_spent_handles_cannot_interfere_with_a_live_drag(self):
        old = self.guest.begin_drag(1, 0, guard=self.guard)
        old.release()
        drag = self.guest.begin_drag(1, 0, guard=self.guard)
        self.trace.reset_mock()
        old.release()
        for gesture, args in ((old.move, (1, 0)), (self.guest.begin_drag, (1, 0)),
                              (self.guest.drag_pointer, (1, 0)), (self.guest.move_pointer, (1, 0)),
                              (self.guest.click_pointer, ("left",)), (self.guest.scroll_pointer, ("up",)),
                              (self.guest.tap_key, ("esc",)), (self.guest.type_key, (ord("a"), False))):
            with self.subTest(gesture=gesture), self.assertRaises(Refused):
                gesture(*args, guard=self.guard)
        self.assertFalse(self.trace.mock_calls)
        drag.release()
        self.assertEqual(self.trace.mock_calls, [button_event("left", False)])

    def test_live_drag_cannot_start_without_a_guard_a_plan_and_one_relative_mouse(self):
        with self.assertRaises(Refused):
            self.guest.begin_drag(1, 0, guard=None)
        self.assertFalse(self.trace.mock_calls)
        self.guest.planner.return_value = {"expected": "paused"}
        with self.assertRaises(Refused):
            self.guest.begin_drag(1, 0, guard=self.guard)
        self.send.assert_not_called()
        self.guest.planner.return_value = {"expected": "running"}
        self.send.side_effect = [MICE * 2, [dict(MICE[0], absolute=True)], MICE]
        self.guard.return_value = False
        for _ in range(3):
            with self.assertRaises(Refused):
                self.guest.begin_drag(1, 0, guard=self.guard)
        self.assertEqual(self.send.mock_calls, [call("query-mice")] * 3)
        self.guard.assert_called_once_with("running")

    def test_a_planner_failure_still_releases_the_live_drag(self):
        drag = self.guest.begin_drag(1, 0, guard=self.guard)
        self.trace.reset_mock()
        self.guest.planner.side_effect = TimeoutError("planner timeout")
        with self.assertRaises(TimeoutError):
            drag.move(1, 0, guard=self.guard)
        drag.release()
        self.assertEqual(self.trace.mock_calls, [
            call.state(), call.plan("transition", "running", "guest-live-drag"), button_event("left", False),
        ])

    def test_live_drag_releases_on_state_plan_or_attendance_refusal(self):
        for states, plan, guard in ((["paused"], "running", True), (["running", "paused"], "running", True),
                                    (["running"], "paused", True), (["running"] * 2, "running", False)):
            with self.subTest(states=states, plan=plan, guard=guard):
                self.guest.state.side_effect = ["running", "running", *states]
                self.guest.planner.side_effect = [{"expected": "running"}, {"expected": plan}]
                self.guard.side_effect = [True, guard]
                drag = self.guest.begin_drag(1, 0, guard=self.guard)
                self.trace.reset_mock()
                with self.assertRaises(Refused):
                    drag.move(1, 0, guard=self.guard)
                drag.release()
                events = [c for c in self.trace.mock_calls
                          if c[0] == "send" and c.args[0] == "input-send-event"]
                self.assertEqual(events, [button_event("left", False)])

    def test_live_drag_pins_the_relative_device_and_releases_even_if_it_changes(self):
        original = dict(MICE[0], index=0, name="PS/2")
        for mouse in (MICE[0], dict(original, index=1), dict(original, name="replacement"),
                      dict(original, index=False), dict(original, current=False), dict(original, absolute=True)):
            with self.subTest(mouse=mouse):
                self.send.return_value = [original]
                drag = self.guest.begin_drag(1, 0, guard=self.guard)
                self.trace.reset_mock()
                self.send.return_value = [mouse]
                with self.assertRaises(Refused):
                    drag.move(1, 0, guard=self.guard)
                self.assertEqual(self.trace.mock_calls[-2:], [
                    call.send("query-mice"), button_event("left", False),
                ])
                self.guard.assert_not_called()

    def test_live_drag_never_targets_a_replacement_even_during_cleanup(self):
        for field in ("process", "monitor", "incarnation"):
            for action in ("move", "release"):
                with self.subTest(field=field, action=action):
                    drag = self.guest.begin_drag(1, 0, guard=self.guard)
                    original = getattr(self.guest, field)
                    replacement = Mock()
                    setattr(self.guest, field, replacement)
                    self.trace.reset_mock()
                    with self.assertRaises(MonitorError):
                        if action == "move":
                            drag.move(1, 0, guard=self.guard)
                        else:
                            drag.release()
                    drag.release()
                    self.assertFalse(self.trace.mock_calls)
                    self.assertFalse(replacement.mock_calls)
                    setattr(self.guest, field, original)

    def test_live_drag_rechecks_binding_after_the_guard(self):
        drag = self.guest.begin_drag(1, 0, guard=self.guard)

        def replace(before):
            self.guest.incarnation = "new"
            return True

        self.send.reset_mock()
        with self.assertRaises(MonitorError):
            drag.move(1, 0, guard=replace)
        drag.release()
        self.send.assert_called_once_with("query-mice")

    def test_live_drag_cleans_up_only_after_a_confirmed_press_on_a_synchronized_monitor(self):
        for replies, error in (([MICE, CommandError("no press")], Refused),
                               ([MICE, {}, CommandError("no motion"), {}], Refused),
                               ([MICE, MonitorError("lost press")], MonitorError),
                               ([MICE, {}, MonitorError("lost motion")], MonitorError),
                               ([MICE, {}, CommandError("no motion"), CommandError("no up")], MonitorError)):
            with self.subTest(replies=replies):
                self.send.reset_mock()
                self.send.side_effect = replies
                with self.assertRaises(error) as failure:
                    self.guest.begin_drag(1, 0, guard=self.guard)
                self.assertNotIsInstance(failure.exception, CommandError)
                self.assertEqual(self.send.call_count, len(replies))
                if len(replies) == 4:
                    self.assertEqual(self.trace.mock_calls[-1], button_event("left", False))

    def test_live_drag_never_retries_after_losing_the_monitor_or_a_release(self):
        for replies, error in (([CommandError("no mice"), {}], Refused),
                               ([MICE, CommandError("no motion"), {}], Refused),
                               ([MonitorError("lost mice")], MonitorError),
                               ([MICE, MonitorError("lost motion")], MonitorError),
                               ([MICE, {}, MonitorError("lost release")], MonitorError),
                               ([MICE, {}, CommandError("no release")], MonitorError)):
            with self.subTest(replies=replies):
                self.send.side_effect = None
                drag = self.guest.begin_drag(1, 0, guard=self.guard)
                self.send.reset_mock()
                self.send.side_effect = replies
                with self.assertRaises(error) as failure:
                    drag.move(1, 0, guard=self.guard)
                    drag.release()
                drag.release()
                self.assertNotIsInstance(failure.exception, CommandError)
                self.assertEqual(self.send.call_count, len(replies))
                if error is Refused:
                    self.assertEqual(self.trace.mock_calls[-1], button_event("left", False))

    def test_each_vertical_notch_is_one_guarded_pair_in_one_command(self):
        for direction in ("up", "down"):
            with self.subTest(direction=direction):
                self.trace.reset_mock()
                self.guest.scroll_pointer(direction, guard=self.guard)
                self.assertEqual(self.trace.mock_calls, [
                    call.state(), call.plan("transition", "running", "guest-scroll"),
                    call.send("query-mice"), call.state(), call.guard("running"),
                    call.send("input-send-event", {"events": [
                        {"type": "btn", "data": {"button": "wheel-" + direction, "down": down}}
                        for down in (True, False)
                    ]}),
                ])

    def test_scroll_needs_an_active_relative_pointer_and_a_fresh_running_guard(self):
        self.send.return_value = [{"current": True, "absolute": True}]
        with self.assertRaises(Refused):
            self.guest.scroll_pointer("up", guard=self.guard)
        self.send.assert_called_once_with("query-mice")
        self.guard.assert_not_called()
        self.send.return_value = MICE
        self.guest.state.side_effect = ["paused", "running", "paused", "running", "running"]
        self.guard.return_value = False
        for _ in range(3):
            with self.assertRaises(Refused):
                self.guest.scroll_pointer("down", guard=self.guard)
        self.assertEqual(self.send.mock_calls, [call("query-mice")] * 3)
        self.guard.assert_called_once_with("running")

    def test_wheel_refusal_or_uncertain_delivery_never_retries(self):
        for error, expected in ((CommandError("refused"), Refused), (MonitorError("timeout"), MonitorError)):
            self.send.reset_mock()
            self.send.side_effect = [MICE, error]
            with self.assertRaises(expected):
                self.guest.scroll_pointer("up", guard=self.guard)
            self.assertEqual(self.send.call_count, 2)

    def test_invalid_fields_and_missing_guard_fail_before_planning(self):
        for value in (501, -501, True, False, 1.0, "2", b"3", None, [], {}):
            for dx, dy in ((value, 1), (1, value)):
                with self.subTest(dx=dx, dy=dy), self.assertRaises(Refused):
                    self.guest.move_pointer(dx, dy, guard=self.guard)
        for value in ("middle", "wheel-up", "Left", "right ", "left\n", b"left", 1, True, None, [], {}):
            with self.subTest(button=value), self.assertRaises(Refused):
                self.guest.click_pointer(value, guard=self.guard)
        for value in ("left", "right", "wheel-up", "Up", "up ", "down\n", "up 2", b"up", -1, True, None, [], {}):
            with self.subTest(direction=value), self.assertRaises(Refused):
                self.guest.scroll_pointer(value, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.scroll_pointer("up", guard=None)
        with self.assertRaises(Refused):
            self.guest.move_pointer(0, 0, guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.click_pointer("left", guard=None)
        self.assertFalse(self.trace.mock_calls)

    def test_missing_ambiguous_and_absolute_pointers_receive_no_input(self):
        for devices in (None, {}, [], [None], [{}], MICE * 2,
                        [{"current": True, "absolute": True}], [{"current": False, "absolute": False}],
                        [{"current": 1, "absolute": 0}]):
            self.send.reset_mock()
            self.send.return_value = devices
            with self.subTest(devices=devices), self.assertRaises(Refused):
                self.guest.click_pointer("left", guard=self.guard)
            self.send.assert_called_once_with("query-mice")
        self.guard.assert_not_called()

    def test_paused_replaced_or_unattended_guest_blocks_input(self):
        self.guest.state.side_effect = ["paused", "running", "paused"]
        for _ in range(2):
            with self.assertRaises(Refused):
                self.guest.move_pointer(1, -1, guard=self.guard)
        self.guest.planner.assert_called_once_with("transition", "running", "guest-move")
        self.guest.state.side_effect = None
        self.guest.planner.return_value = {"expected": "paused"}
        with self.assertRaises(Refused):
            self.guest.click_pointer("left", guard=self.guard)
        self.send.assert_called_once_with("query-mice")
        self.guard.assert_not_called()
        self.guest.planner.return_value = {"expected": "running"}
        for value in (False, None, 1):
            self.guard.return_value = value
            self.send.reset_mock()
            with self.assertRaises(Refused):
                self.guest.click_pointer("right", guard=self.guard)
            self.send.assert_called_once_with("query-mice")

    def test_general_actions_cannot_dispatch_pointer_input(self):
        for operation in ("guest-move", "guest-click", "guest-drag", "guest-scroll",
                          "guest-live-drag", "guest-down", "guest-up",
                          "wheel-up", "wheel-down", "input-send-event"):
            with self.assertRaises(Refused):
                self.guest.act(operation, "left")
        self.send.assert_not_called()

    def test_refusal_before_a_press_is_recoverable_and_never_retried(self):
        self.send.side_effect = [CommandError("no mice"), MICE, CommandError("no down"),
                                 MICE, CommandError("no movement")]
        for _ in range(2):
            with self.assertRaises(Refused):
                self.guest.click_pointer("left", guard=self.guard)
        with self.assertRaises(Refused):
            self.guest.move_pointer(-1, 1, guard=self.guard)
        self.assertEqual(self.send.call_count, 5)

    def test_uncertain_press_or_release_is_fatal_without_retry(self):
        for commands in ([MICE, MonitorError("timeout")],
                         [MICE, {}, MonitorError("disconnected")],
                         [MICE, {}, CommandError("no up")]):
            self.send.reset_mock()
            self.send.side_effect = commands
            with self.assertRaises(MonitorError) as failure:
                self.guest.click_pointer("right", guard=self.guard)
            self.assertNotIsInstance(failure.exception, CommandError)
            self.assertEqual(self.send.call_count, len(commands))
