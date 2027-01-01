# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the boundary between proposals, operator input and QMP dispatch."""

from contextlib import redirect_stderr
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from desk import DRAG_LIMIT_MS, Desk, INPUT_FRAME_MS, Lines, REVIEW_MS, WATCH_TIMEOUT_MS, channel_open, control, request_pipe
from history import recording, read_history
from monitor import CommandError, MonitorClosed, MonitorError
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
        guest.incarnation = "provider-1"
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
                             "status": before, "screen": before, "guest-key": "running",
                             "guest-type": "running", "guest-move": "running",
                             "guest-click": "running", "guest-scroll": "running", "guest-drag": "running",
                             "guest-live-drag": "running", "shutdown": "stopped"}[action]}

    def execute(self, command):
        if command == "query-status":
            return {"status": self.state}
        self.sent.append(command)
        self.state = {"stop": "paused", "cont": "running"}[command]

    def press(self, button):
        self.desk.input(f"{self.desk.revision} {button}".encode())

    def install_screen(self, after=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        slot = base / "screen"
        slot.mkdir(mode=0o700)
        self.desk.preview = slot / "preview.png"
        self.desk.guest.scratch = base

        def execute(command, arguments=None):
            if command == "query-mice":
                return [{"current": True, "absolute": False}]
            if command == "input-send-event":
                events = arguments["events"]
                if events[0]["type"] == "rel":
                    self.sent.append(("move", *(event["data"]["value"] for event in events)))
                elif events[0]["type"] == "btn":
                    self.sent.extend((event["data"]["button"], event["data"]["down"]) for event in events)
                else:
                    self.sent.append(tuple(event["data"]["key"]["data"] for event in events
                                           if event["data"]["down"]))
                return {}
            if command == "send-key":
                self.sent.append(arguments["keys"][0]["data"])
                return {}
            if command != "screendump":
                return self.execute(command)
            self.sent.append(command)
            self.assertEqual(arguments, {"format": "png", "filename": str(base / "frame.png")})
            (base / "frame.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([len(self.sent)]))
            if after:
                after()

        self.desk.guest.monitor.execute.side_effect = execute
        return self.desk.preview

    def streaming_desk(self):
        frame = self.install_screen()
        self.desk.stream = True
        guest = self.desk.guest
        guest.stream_status = "ready"
        guest._viewer = None
        guest._renew = False
        receiver = patch("provider.ScreenStream")
        viewer = receiver.start().return_value
        self.addCleanup(receiver.stop)
        viewer.frame.return_value = b"\x89PNG\r\n\x1a\nnew"
        self.press("preview")
        self.press("watch")
        guest.monitor.connect_display.assert_not_called()
        return guest, viewer, frame

    def advance_stream(self):
        self.press(f"shown {self.desk.captures}")
        self.clock = self.desk.watch_due
        self.desk.poll_watch()

    def test_stream_is_lazy_reused_and_retired_by_freeze_and_back(self):
        guest, viewer, frame = self.streaming_desk()
        self.desk.request(b"stream")
        self.press("shown 10")
        self.assertIsNone(self.desk.watch_due)
        self.advance_stream()
        self.assertEqual(guest.stream_status, "stream")
        self.assertEqual(frame.read_bytes(), viewer.frame.return_value)
        self.advance_stream()
        guest.monitor.connect_display.assert_called_once_with()
        self.assertEqual(self.sent, ["screendump"])
        self.assertEqual(viewer.frame.call_count, 2)
        self.press("freeze")
        viewer.close.assert_called_once()
        self.assertTrue(frame.is_file())
        self.assertEqual(guest.stream_status, "ready")
        self.press("watch")
        self.advance_stream()
        self.assertEqual(guest.monitor.connect_display.call_count, 2)
        self.press("back")
        self.assertEqual(viewer.close.call_count, 2)
        self.assertFalse(frame.exists())

    def test_slow_stream_is_renewed_only_after_acknowledgement(self):
        guest, viewer, _ = self.streaming_desk()
        with patch("provider.time.monotonic", side_effect=[0.0, 0.21]):
            self.advance_stream()
        self.assertIsNone(self.desk.watch_due)
        viewer.close.assert_not_called()
        self.advance_stream()
        viewer.close.assert_called_once()
        self.assertEqual(guest.monitor.connect_display.call_count, 2)

    def test_stream_falls_back_once_on_timeout_without_renewing_the_old_frame(self):
        guest, viewer, frame = self.streaming_desk()
        viewer.frame.side_effect = TimeoutError
        self.advance_stream()
        self.assertEqual(guest.stream_status, "fallback")
        viewer.close.assert_called_once()
        self.assertEqual(self.desk.captures, 2)
        self.assertEqual(frame.read_bytes()[-1], 2)
        self.press("shown 2")
        self.assertEqual(self.desk.watch_due - self.clock, 250)
        self.advance_stream()
        self.assertEqual(self.sent, ["screendump"] * 3)
        guest.monitor.connect_display.assert_called_once()

    def test_exit_during_stream_fallback_retires_viewer_without_more_qmp(self):
        guest, viewer, frame = self.streaming_desk()

        def disconnect(**kwargs):
            guest.monitor.execute.reset_mock()
            guest.monitor.execute.side_effect = MonitorClosed("closed")
            raise ConnectionResetError

        viewer.frame.side_effect = disconnect
        guest.process.wait.return_value = 0
        with patch("desk._control_loop", side_effect=lambda *_: self.advance_stream()):
            self.assertTrue(control(self.desk, None, None, None))
        guest.monitor.execute.assert_called_once_with("query-status")
        guest.process.wait.assert_called_once_with(timeout=2)
        viewer.close.assert_called_once()
        self.assertFalse(frame.exists())
        self.assertEqual(self.sent, ["screendump"])

    def test_stream_rechecks_after_connect_before_first_frame(self):
        guest, viewer, frame = self.streaming_desk()
        guest.monitor.connect_display.side_effect = lambda: setattr(self, "live", False)
        self.advance_stream()
        viewer.frame.assert_not_called()
        viewer.close.assert_called_once()
        self.assertFalse(frame.exists())
        self.assertEqual(self.sent, ["screendump"])

    def test_stream_never_publishes_to_a_replacement_or_retries_on_lost_monitor(self):
        guest, viewer, frame = self.streaming_desk()

        def replace(**kwargs):
            guest.incarnation = "replacement"
            return b"\x89PNG\r\n\x1a\nnew"

        viewer.frame.side_effect = replace
        self.advance_stream()
        self.assertEqual(self.desk.view, "unavailable")
        self.assertFalse(frame.exists())
        viewer.close.assert_called_once()
        self.press("back")
        self.press("preview")
        self.press("watch")
        guest.monitor.connect_display.side_effect = MonitorError("lost reply")
        with self.assertRaisesRegex(MonitorError, "lost reply"):
            self.advance_stream()
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.assertFalse(frame.exists())

    def test_lost_attendance_during_stream_timeout_prevents_fallback_capture(self):
        _, viewer, frame = self.streaming_desk()

        def expire(**kwargs):
            self.clock += WATCH_TIMEOUT_MS
            raise TimeoutError()

        viewer.frame.side_effect = expire
        self.advance_stream()
        self.assertFalse(frame.exists())
        self.assertEqual(self.sent, ["screendump"])

    def test_private_stills_require_fresh_local_input_and_leave_no_history(self):
        history = self.record_session()
        frame = self.install_screen()
        for request in (b"screen", b"preview", b"refresh", b"back"):
            self.desk.request(request)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.emit.call_count, 4)
        self.emit.reset_mock()
        self.press("preview")
        self.assertEqual(frame.stat().st_mode & 0o777, 0o600)
        initial = frame.read_bytes()
        self.assertFalse((self.desk.guest.scratch / "frame.png").exists())
        for key in ("preview", "end", "pause", "allow", "ask status"):
            self.press(key)
        self.desk.input(b"1 refresh")
        self.assertEqual(self.sent, ["screendump"])
        self.press("refresh")
        self.assertNotEqual(frame.read_bytes(), initial)
        self.assertEqual(self.desk.generation, 1)
        self.press("back")
        self.press("refresh")
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.emit.assert_not_called()
        self.worker.assert_not_called()
        self.assertFalse(list(frame.parent.iterdir()))
        self.assertFalse(read_history(history).entries)

    def test_preview_and_proposals_cannot_overlap(self):
        frame = self.install_screen()
        self.proposal(b"pause")
        self.press("preview")
        self.assertFalse(frame.exists())
        self.press("deny")
        self.press("preview")
        self.proposal(b"shutdown")
        self.assertIsNone(self.desk.review)
        self.emit.assert_called_with("denied")
        self.assertEqual(self.sent, ["screendump"])
        self.state = "paused"
        self.desk.observe()
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())

    def test_back_cannot_promote_a_simultaneous_pipe_request_to_review(self):
        frame = self.install_screen()
        self.press("preview")
        revision = self.desk.revision
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        ui, buttons = os.pipe()
        caller, requests = os.pipe()
        with os.fdopen(ui, "rb") as display, os.fdopen(buttons, "wb", buffering=0) as clicks, \
             os.fdopen(caller, "rb") as source, os.fdopen(requests, "wb", buffering=0) as sink, \
             tempfile.TemporaryFile() as output, patch("sys.stdin", source), patch("sys.stdout", output):
            clicks.write(b"ready\n")

            def start():
                # Both descriptors must be readable on the very first poll.
                sink.write(b"status\n")
                clicks.write(f"{revision} back\n".encode())

            self.desk.start = start
            # Stop after the UI and request have each had a turn. A pending
            # review would be cancelled on exit, also emitting a denial.
            self.desk.guest.process.poll.side_effect = [None, None, 0]
            self.desk.guest.process.returncode = 0
            with patch.object(self.desk, "offer", wraps=self.desk.offer) as offer:
                control(self.desk, Mock(stdout=display), frame.parent.parent / "panel", plan)
                offer.assert_not_called()
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())
        self.emit.assert_called_once_with("denied")
        self.worker.assert_not_called()

    def test_preview_is_not_a_model_operation(self):
        model = self.local_assistant()
        frame = self.install_screen()
        model.poll.return_value = "preview"
        self.press("ask Show guest screen")
        self.press("preview")
        self.desk.poll_model()
        self.assertFalse(frame.exists())
        self.assertIsNone(self.desk.review)
        self.press("preview")
        self.desk.ask(b"pause")
        self.assertTrue(frame.exists())
        model.start.assert_called_once_with(b"Show guest screen")
        self.worker.assert_not_called()

    def test_screen_rechecks_attendance_and_caller_binding_after_planning(self):
        frame = self.install_screen()
        for change in (lambda: setattr(self, "live", False),
                       lambda: setattr(self.desk.guest, "incarnation", "different"),
                       lambda: setattr(self.desk, "generation", 2),
                       lambda: setattr(self, "clock", self.clock + REVIEW_MS)):
            self.live = True
            self.desk.guest.planner = lambda *args: change() or self.plan(*args)
            self.press("preview")
            self.assertEqual(self.desk.view, "unavailable")
            self.press("back")
        self.assertFalse(frame.exists())
        self.assertEqual(self.sent, [])

    def test_failed_refresh_clears_both_copies_and_allows_retry(self):
        def fail():
            if len(self.sent) == 2:
                raise CommandError("failed")

        frame = self.install_screen(fail)
        self.press("preview")
        self.assertTrue(frame.exists())
        self.press("refresh")
        self.assertEqual(self.desk.view, "unavailable")
        self.assertFalse(list(frame.parent.iterdir()))
        self.assertFalse((self.desk.guest.scratch / "frame.png").exists())
        self.press("refresh")
        self.assertEqual(self.desk.view, "preview")
        self.assertTrue(frame.exists())

    def test_attendance_lost_during_capture_suppresses_publication(self):
        frame = self.install_screen(lambda: setattr(self, "live", False))
        self.press("preview")
        self.assertEqual(self.sent, ["screendump"])
        self.assertEqual(self.desk.view, "unavailable")
        self.assertFalse(list(frame.parent.iterdir()))

    def test_broken_monitor_remains_fatal_during_preview(self):
        frame = self.install_screen(Mock(side_effect=MonitorError("QMP timeout")))
        with self.assertRaisesRegex(MonitorError, "QMP timeout"):
            self.press("preview")
        self.assertFalse(list(frame.parent.iterdir()))

    def begin_watch(self, after=None):
        frame = self.install_screen(after)
        self.press("preview")
        self.press("watch")
        self.assertEqual(self.desk.view, "watch")
        return frame

    def advance_watch(self, milliseconds):
        self.clock += milliseconds
        self.desk.poll_watch()

    def test_tablet_console_keeps_typing_and_keys_but_blocks_relative_trackpad(self):
        self.desk.tablet = True
        self.begin_watch()
        self.press("shown 1")
        self.press("trackpad")
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.selects_controls(b"typing"))
        self.assertTrue(self.desk.selects_controls(b"keys"))

    def begin_keys(self):
        frame = self.begin_watch()
        self.press("shown 1")
        self.press("keys")
        self.press("shown 1")
        self.advance_watch(250)
        self.press("shown 2")
        self.assertEqual(self.desk.view, "keys")
        return frame

    def test_guest_keys_need_a_new_displayed_frame_and_one_revision_per_tap(self):
        history = self.record_session()
        self.begin_watch()
        self.press("shown 1")
        self.press("tap up 1")
        self.press("keys")
        self.press("shown 1")
        self.press("tap up 1")
        self.advance_watch(250)
        self.press("tap up 2")
        self.press("shown 2")
        for button in ("tap up 1", "tap up 02", "tap up 3", "tap ret 2", "tap Shift 2",
                       "tap enter", "tap down 2 ", "tap up down 2", "pause", "end", "freeze"):
            self.press(button)
        self.assertEqual(self.sent, ["screendump"] * 2)
        revision = self.desk.revision
        self.press("tap enter 2")
        self.assertGreater(self.desk.revision, revision)
        self.desk.input(f"{revision} tap enter 2".encode())
        self.press("shown 2")
        self.press("tap enter 2")
        self.assertEqual(self.sent, ["screendump", "screendump", "ret"])
        self.advance_watch(250)
        self.press("shown 3")
        self.press("tap right 3")
        self.assertEqual(self.sent[-2:], ["screendump", "right"])
        self.press("done")
        self.press("shown 3")
        self.press("tap up 3")
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent[-1], "right")
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_tap_uses_the_last_displayed_frame_while_a_successor_is_in_flight(self):
        self.begin_keys()
        self.advance_watch(250)
        self.press("tap down 3")
        self.assertEqual(self.sent, ["screendump"] * 3)
        self.press("tap down 2")
        self.assertEqual(self.sent[-1], "down")
        self.press("shown 3")
        self.press("tap down 3")
        self.assertEqual(self.sent.count("down"), 1)
        self.advance_watch(250)
        self.press("shown 4")
        self.press("tap down 2")
        self.assertEqual(self.sent[-1], "screendump")

    def test_exits_immediately_after_open_or_tap_survive_a_pending_redraw(self):
        frame = self.begin_watch()
        revision = self.desk.revision
        self.press("keys")
        self.desk.input(f"{revision} back".encode())
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())
        self.press("preview")
        self.press("watch")
        for exit_action, expected in (("done", "watch"), ("back", "desk")):
            self.press("keys")
            self.press(f"shown {self.desk.captures}")
            self.advance_watch(250)
            self.press(f"shown {self.desk.captures}")
            # A second event can be in the same display read, or waiting
            # behind the planner, before Ny has received the new revision.
            revision = self.desk.revision
            tap = f"{revision} tap down {self.desk.captures}".encode()
            self.desk.input(tap)
            self.desk.input(tap)
            self.desk.input(f"{revision} {exit_action}".encode())
            self.assertEqual(self.desk.view, expected)
        self.assertEqual(self.sent.count("down"), 2)
        self.assertFalse(frame.exists())
        self.press("preview")
        self.press("watch")
        self.press("keys")
        self.desk.input(f"{revision} back".encode())
        self.assertEqual(self.desk.view, "keys")

    def test_old_frames_cannot_be_freshened_by_repaint_or_mode_change(self):
        self.begin_keys()
        self.clock += INPUT_FRAME_MS
        self.press("shown 2")
        self.press("tap enter 2")
        self.assertEqual(self.desk.input_notice, "Key not sent")
        self.press("done")
        self.press("keys")
        self.press("shown 2")
        self.press("tap enter 2")
        self.assertEqual(self.sent, ["screendump"] * 2)

    def test_key_guard_rechecks_display_subject_state_and_deadline_after_planning(self):
        frame = self.begin_keys()
        for change in (lambda: setattr(self, "live", False),
                       lambda: setattr(self.desk.guest, "incarnation", "replacement"),
                       lambda: setattr(self.desk, "generation", 2),
                       lambda: setattr(self.desk, "operator", "other"),
                       lambda: setattr(self.desk.guest.process.poll, "return_value", 0),
                       lambda: setattr(self, "state", "paused"),
                       lambda: setattr(self, "clock", self.clock + INPUT_FRAME_MS),
                       frame.unlink):
            with self.subTest(change=change):
                def slow(*args):
                    answer = self.plan(*args)
                    change()
                    return answer
                self.desk.guest.planner = slow
                self.press(f"tap enter {self.desk.captures}")
                self.assertEqual(self.desk.input_notice, "Key not sent")
                self.assertNotIn("ret", self.sent)
                self.live = True
                self.state = "running"
                self.desk.guest.incarnation = "provider-1"
                self.desk.generation = 1
                self.desk.operator = self.desk.image_owner[0]
                self.desk.guest.process.poll.return_value = None
                self.desk.guest.planner = self.plan
                self.advance_watch(250)
                self.press(f"shown {self.desk.captures}")

    def test_private_key_row_rejects_pipe_requests_and_stale_input(self):
        frame = self.begin_keys()
        for request in (b"keys", b"guest-key", b"tap up 2", b"key-up", b"status", b"pause"):
            self.desk.request(request)
            self.emit.assert_called_once_with("denied")
            self.emit.reset_mock()
        self.press("missing 2")
        self.press("tap up 2")
        self.assertFalse(frame.exists())
        self.assertEqual(self.desk.view, "unavailable")
        self.press("back")
        self.press("keys")
        self.press("tap up 2")
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.worker.assert_not_called()

    def test_guest_keys_do_not_accept_the_local_classifier_as_a_source(self):
        model = self.local_assistant()
        model.poll.return_value = "guest-key"
        self.press("ask Press enter")
        self.desk.poll_model()
        self.assertIsNone(self.desk.review)
        self.begin_keys()
        self.press("ask Press enter")
        self.desk.ask(b"pause")
        model.start.assert_called_once_with(b"Press enter")
        self.assertEqual(self.sent, ["screendump"] * 2)

    def test_failed_key_is_not_retried_and_broken_monitor_is_fatal(self):
        self.begin_keys()
        with patch.object(self.desk.guest, "planner", side_effect=subprocess.TimeoutExpired("planner", 5)):
            self.press("tap up 2")
        self.press("tap up 2")
        self.advance_watch(250)
        self.press("shown 3")
        self.assertEqual(self.sent, ["screendump"] * 3)
        self.desk.guest.monitor.execute.side_effect = MonitorError("QMP timeout")
        with self.assertRaisesRegex(MonitorError, "QMP timeout"):
            self.press("tap enter 3")

    def arm_input(self, mode):
        self.press(mode)
        self.press(f"shown {self.desk.captures}")
        self.advance_watch(250)
        self.press(f"shown {self.desk.captures}")
        self.assertEqual(self.desk.view, mode)
        return self.desk.captures

    def test_drag_requires_a_trackpad_and_a_fresh_frame_on_both_sides_of_selection(self):
        self.begin_watch()
        self.press("drag")
        self.assertEqual(self.desk.view, "watch")
        self.press("trackpad")
        self.press("drag")
        self.assertEqual(self.desk.view, "trackpad")
        self.press("shown 1")
        self.advance_watch(250)
        self.press("shown 2")
        self.clock += INPUT_FRAME_MS
        self.press("drag")
        self.assertEqual(self.desk.view, "trackpad")
        self.advance_watch(250)
        self.press("shown 3")
        self.press("drag")
        self.assertEqual(self.desk.view, "drag")
        self.press("shown 3")
        self.press("drop 3 4 3")
        self.assertEqual(self.desk.view, "trackpad")
        self.assertEqual(self.sent, ["screendump"] * 3)

    def test_drag_finishes_once_and_restores_ordinary_motion_without_storing_a_stroke(self):
        history = self.record_session()
        self.begin_watch()
        self.arm_input("trackpad")
        self.arm_input("drag")
        revision = self.desk.revision
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        panel = self.desk.snapshot(plan).split("|")
        self.press("drop -229 161 3")
        self.desk.input(f"{revision} drop -229 161 3".encode())
        self.press("shown 3")
        self.press("click left 3")
        panel[0], panel[8], panel[13] = str(revision + 1), "pending", "trackpad"
        self.assertEqual(self.desk.snapshot(plan).split("|"), panel)
        self.advance_watch(250)
        self.press("shown 4")
        self.assertEqual(self.desk.snapshot(plan).split("|")[8], "Sent drag")
        self.press("drop 10 20 4")
        self.press("move 10 20 4")
        self.assertEqual(self.sent, ["screendump"] * 3 + [
            ("left", True), ("move", -229, 161), ("left", False), "screendump", ("move", 10, 20)])
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def rearm_drag(self):
        # After every attempt the trackpad needs its own fresh frame.
        self.assertEqual(self.desk.view, "trackpad")
        self.advance_watch(250)
        self.press(f"shown {self.desk.captures}")
        return self.arm_input("drag")

    def test_drag_rejects_noncanonical_or_stale_drops_and_disarms_on_each_attempt(self):
        self.begin_watch()
        self.arm_input("trackpad")
        for stroke in ("0 0", "1 162", "-230 0", "1 -0", "00 1", "+2 1", "1.5 5", "1 2 3", "1  1", "2"):
            with self.subTest(stroke=stroke):
                frame = self.rearm_drag()
                self.press(f"drop {stroke} {frame}")
                self.assertEqual(self.desk.view, "trackpad")
                self.assertEqual(self.desk.input_notice, "Drag not confirmed")
                self.press(f"drop 2 2 {frame}")
        frame = self.rearm_drag()
        self.press(f"drop 1 2 {frame - 1}")
        self.assertEqual(self.desk.view, "trackpad")
        frame = self.rearm_drag()
        self.clock += INPUT_FRAME_MS
        self.press(f"drop 1 2 {frame}")
        self.assertEqual(self.desk.view, "trackpad")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_drag_is_exclusive_and_a_queued_exit_supersedes_the_mode(self):
        self.begin_watch()
        self.arm_input("trackpad")
        self.arm_input("drag")
        for other in ("move 1 2 3", "click left 3", "scroll down 3", "slide 2 3 3 3", "live", "tap enter 3",
                      "press 1 3 87 0", "pause", "guest-down", "guest-up", "drag", "typing"):
            self.press(other)
        self.assertEqual(self.desk.view, "drag")
        revision = self.desk.revision
        self.press("trackpad")
        self.desk.input(f"{revision} drop 1 2 3".encode())
        self.desk.input(f"{revision} done".encode())
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent, ["screendump"] * 3)

    def test_drag_rechecks_the_displayed_guest_at_commit_and_spends_a_refused_plan(self):
        self.begin_watch()
        self.arm_input("trackpad")
        for obj, field, value in ((self.desk, "generation", 2), (self.desk.guest, "incarnation", "other"),
                                  (self.desk, "operator", "new"), (self, "live", False), (self, "clock", None)):
            with self.subTest(field=field):
                frame = self.rearm_drag()

                def delayed(*args):
                    result = self.plan(*args)
                    setattr(obj, field, self.clock + INPUT_FRAME_MS if field == "clock" else value)
                    return result

                with patch.object(obj, field, getattr(obj, field)), patch.object(self.desk.guest, "planner", delayed):
                    self.press(f"drop -5 1 {frame}")
                self.assertEqual(self.desk.view, "trackpad")
                self.assertEqual(self.desk.input_notice, "Drag not confirmed")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_drag_withdrawal_or_a_lost_monitor_never_replays_the_gesture(self):
        self.begin_watch()
        self.arm_input("trackpad")
        self.arm_input("drag")
        revision = self.desk.revision
        self.desk.registration = Mock()
        self.desk.registration.current.return_value = False
        self.desk.check_registration()
        self.assertEqual(self.desk.view, "watch")
        self.desk.input(f"{revision} drop 2 3 3".encode())
        self.assertEqual(self.sent, ["screendump"] * 3)
        self.arm_input("trackpad")
        frame = self.arm_input("drag")
        self.desk.guest.monitor.execute.side_effect = MonitorError("monitor lost")
        with self.assertRaisesRegex(MonitorError, "monitor lost"):
            self.press(f"drop 2 3 {frame}")
        self.assertIsNone(self.desk.input_frame)

    def arm_live_drag(self):
        self.arm_input("trackpad")
        self.arm_input("drag")
        return self.arm_input("pull")

    def begin_live_drag(self):
        frame = self.begin_watch()
        self.arm_live_drag()
        self.press("carry 15 -8 4 4")
        self.assertEqual(self.sent[4:], [("left", True), ("move", 15, -8)])
        return frame

    def test_live_drag_needs_drag_once_and_a_new_frame_before_pressing(self):
        self.begin_watch()
        self.press("pull")
        self.assertEqual(self.desk.view, "watch")
        self.arm_input("trackpad")
        self.press("pull")
        self.assertEqual(self.desk.view, "trackpad")
        self.press("drag")
        self.press("pull")
        self.assertEqual(self.desk.view, "trackpad")
        self.advance_watch(250)
        self.press("shown 3")
        self.arm_input("drag")
        self.press("pull")
        self.assertEqual(self.desk.view, "pull")
        self.press("carry 2 3 4 4")
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent, ["screendump"] * 4)

    def test_expired_live_drag_selection_restores_the_trackpad_and_allows_a_retry(self):
        self.begin_watch()
        self.arm_input("trackpad")
        self.arm_input("drag")
        revision = self.desk.revision
        self.clock += INPUT_FRAME_MS
        self.press("pull")
        self.assertEqual(self.desk.revision, revision + 1)
        self.assertEqual(self.desk.input_notice, "Drag not confirmed")
        self.desk.input(f"{revision} drop 2 4 3".encode())
        self.rearm_drag()
        number = self.arm_input("pull")
        self.assertEqual(self.sent, ["screendump"] * number)
        self.press(f"carry 2 4 {number} {number}")
        self.press("release")
        self.assertEqual(self.sent[number:], [("left", True), ("move", 2, 4), ("left", False)])

    def test_live_drag_can_reverse_and_release_before_the_next_display_ack(self):
        history = self.record_session()
        self.begin_live_drag()
        revision = self.desk.revision
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        panel = self.desk.snapshot(plan)
        self.assertEqual(panel.split("|")[8], "Dragging")
        self.assertNotIn("-8", panel)
        self.advance_watch(60)
        self.press("shown 5")
        self.press("carry -15 8 4 5")
        self.advance_watch(60)
        self.press("release")
        self.desk.input(f"{revision} carry 99 0 5 6".encode())
        self.desk.input(f"{revision} release".encode())
        self.assertEqual(self.desk.view, "trackpad")
        self.assertEqual(self.desk.snapshot(plan).split("|")[8], "pending")
        self.press("shown 6")
        self.press("move 1 2 6")
        self.advance_watch(250)
        self.press("shown 7")
        self.assertEqual(self.desk.input_notice, "Sent drag")
        self.press("move 1 2 7")
        self.assertEqual(self.sent[6:], ["screendump", ("move", -15, 8), "screendump",
                                         ("left", False), "screendump", ("move", 1, 2)])
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_live_drag_disarms_on_replayed_malformed_or_interrupted_motion(self):
        self.begin_watch()
        for invalid in ("carry 1 1 {0} {0}", "carry 0 0 {1} {1}", "carry 230 0 {1} {1}", "carry 0 -162 {1} {1}",
                        "carry -01 0 {1} {1}", "slide 1 2 {1} {1}", "drop 5 1 {1}", "click left {1}", "done", ""):
            with self.subTest(invalid=invalid):
                number = self.arm_live_drag()
                self.press(f"carry -229 161 {number} {number}")
                revision = self.desk.revision
                self.advance_watch(60)
                self.press(f"shown {number + 1}")
                if invalid:
                    self.press(invalid.format(number, number + 1))
                else:
                    self.desk.input(b"")
                self.desk.input(f"{revision} carry 20 0 {number + 1} {number + 1}".encode())
                self.assertEqual(self.desk.view, "watch")
                self.assertEqual(self.sent[-4:], [("left", True), ("move", -229, 161), "screendump", ("left", False)])

    def test_live_drag_releases_if_a_spent_frame_expires_during_motion_planning(self):
        self.begin_live_drag()
        self.advance_watch(60)
        self.press("shown 5")

        def delayed(*args):
            self.clock += INPUT_FRAME_MS - 60
            return self.plan(*args)

        with patch.object(self.desk.guest, "planner", delayed):
            self.press("carry 20 0 4 5")
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent[6:], ["screendump", ("left", False)])

    def test_live_drag_limit_is_not_renewed_by_paints_or_motion(self):
        self.begin_live_drag()
        for _ in range(DRAG_LIMIT_MS // 250 - 1):
            self.advance_watch(250)
            number = self.desk.captures
            self.press(f"shown {number}")
        self.press(f"carry 5 7 {number} {number}")
        self.advance_watch(249)
        self.assertEqual(self.desk.view, "pull")
        self.advance_watch(1)
        self.assertEqual(self.desk.view, "trackpad")
        self.assertEqual(self.desk.input_notice, "Drag ended")
        self.assertEqual(self.sent[-3:], [("move", 5, 7), "screendump", ("left", False)])

    def test_live_drag_releases_without_new_input_when_the_display_stalls(self):
        self.begin_live_drag()
        self.advance_watch(60)
        self.advance_watch(WATCH_TIMEOUT_MS)
        self.assertEqual(self.desk.view, "desk")
        self.assertEqual(self.sent[6:], ["screendump", ("left", False)])

    def test_live_drag_releases_on_withdrawal_and_local_exit(self):
        self.begin_live_drag()
        self.desk.registration = Mock()
        self.desk.registration.current.return_value = False
        self.desk.check_registration()
        self.assertEqual(self.desk.view, "watch")
        self.desk.hide_screen()
        self.assertEqual(self.sent[6:], [("left", False)])

    def test_live_drag_releases_when_attendance_ends_or_capture_fails(self):
        self.begin_live_drag()
        with patch.object(self.desk.guest, "planner", side_effect=subprocess.TimeoutExpired("planner", 5)):
            self.advance_watch(60)
        self.assertEqual(self.desk.view, "unavailable")
        self.assertEqual(self.sent[6:], [("left", False)])
        self.press("back")
        self.press("preview")
        self.press("watch")
        number = self.arm_live_drag()
        self.press(f"carry 1 2 {number} {number}")
        self.live = False
        self.advance_watch(1)
        self.assertEqual(self.desk.view, "desk")
        self.assertEqual(self.sent[-3:], [("left", True), ("move", 1, 2), ("left", False)])

    def test_live_drag_ends_on_external_pause_without_resuming_the_guest(self):
        self.begin_live_drag()
        self.state = "paused"
        self.desk.observe()
        self.assertEqual((self.desk.view, self.desk.state), ("desk", "paused"))
        self.assertEqual(self.sent[6:], [("left", False)])

    def test_live_drag_never_releases_to_a_changed_guest(self):
        self.begin_live_drag()
        self.desk.guest.incarnation = "replacement"
        with self.assertRaisesRegex(MonitorError, "Guest changed"):
            self.desk.poll_watch()
        self.desk.hide_screen()
        self.assertEqual(self.sent[6:], [])

    def test_live_drag_done_takes_priority_over_expiry(self):
        self.begin_live_drag()
        self.clock = self.desk.drag_until
        self.desk.watch_until = self.clock + WATCH_TIMEOUT_MS
        self.press("done")
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent[6:], [("left", False)])

    def test_live_drag_does_not_reuse_a_monitor_lost_during_an_unrelated_capture(self):
        self.begin_live_drag()
        monitor = self.desk.guest.monitor
        monitor.execute.reset_mock()
        monitor.execute.side_effect = MonitorError("lost monitor")
        with self.assertRaisesRegex(MonitorError, "lost monitor"):
            self.advance_watch(60)
        self.desk.hide_screen()
        monitor.execute.assert_called_once_with("query-status")

    def test_display_eof_releases_the_guest_before_viewer_teardown(self):
        frame = self.begin_live_drag()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        self.desk.pipe = "closed"
        ui, buttons = os.pipe()
        with os.fdopen(ui, "rb") as display, os.fdopen(buttons, "wb", buffering=0) as presses:
            presses.write(b"ready\n")
            self.desk.start = presses.close
            with self.assertRaisesRegex(RuntimeError, "closed unexpectedly"):
                control(self.desk, Mock(stdout=display), frame.parent.parent / "panel", plan)
        self.desk.hide_screen()
        self.assertEqual(self.sent[6:], [("left", False)])

    def begin_live(self):
        self.begin_watch()
        self.arm_input("trackpad")
        return self.arm_input("live")

    def test_live_move_needs_a_local_trackpad_and_another_confirmed_image(self):
        self.begin_watch()
        self.press("live")
        self.assertEqual(self.desk.view, "watch")
        self.press("trackpad")
        self.press("live")
        self.assertEqual(self.desk.view, "trackpad")
        self.press("shown 1")
        self.advance_watch(250)
        self.press("shown 2")
        self.press("slide 1 0 2 2")
        self.press("live")
        self.press("shown 2")
        self.advance_watch(250)
        self.press("slide 1 0 3 3")
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent, ["screendump"] * 3)

    def test_live_moves_spend_frames_advance_only_the_next_capture_and_keep_coordinates_private(self):
        history = self.record_session()
        self.begin_live()
        revision = self.desk.revision
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        before = self.desk.snapshot(plan).split("|")
        self.press("slide 120 -32 3 3")
        before[8] = "Sent movement"
        self.assertEqual(self.desk.snapshot(plan).split("|"), before)
        self.advance_watch(59)
        self.assertEqual(self.desk.captures, 3)
        self.advance_watch(1)
        self.assertEqual(self.desk.captures, 4)
        self.advance_watch(250)
        self.assertEqual(self.desk.captures, 4)
        self.press("shown 4")
        self.press("shown 4")
        self.press("slide -10 20 3 4")
        self.assertEqual(self.desk.revision, revision)
        self.assertEqual(self.sent[3:], [("move", 120, -32), "screendump", ("move", -10, 20)])
        self.advance_watch(60)
        self.press("shown 5")
        self.advance_watch(249)
        self.assertEqual(self.desk.captures, 5)
        self.advance_watch(1)
        self.assertEqual(self.desk.captures, 6)
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_live_moves_fail_closed_on_replay_and_do_not_schedule_over_an_unconfirmed_capture(self):
        self.begin_live()
        self.advance_watch(250)
        self.press("slide 12 0 3 3")
        self.assertIsNone(self.desk.watch_due)
        self.press("shown 3")
        self.press("slide 12 0 3 3")
        self.assertEqual(self.desk.view, "watch")
        self.press("shown 4")
        self.press("slide 12 0 3 4")
        self.assertEqual(self.sent[4:], [("move", 12, 0)])

    def test_live_mode_cannot_reuse_a_sample_after_expiry_or_across_two_frames(self):
        self.begin_live()
        self.advance_watch(250)
        self.press("shown 4")
        self.clock += INPUT_FRAME_MS - 250
        self.press("slide 7 -12 3 4")
        self.assertEqual(self.desk.view, "watch")
        self.arm_input("trackpad")
        frame = self.arm_input("live")
        for i in (1, 2):
            self.advance_watch(250)
            self.press(f"shown {frame + i}")
        self.press(f"slide 7 -12 {frame} {frame + 2}")
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_live_mode_never_accepts_clicks_wheel_typing_or_requests(self):
        self.begin_live()
        for action in ("click left 3", "move 10 -1 3", "scroll down 3", "tap up 3",
                       "press 1 3 116 0", "typing", "pause", "ask pause"):
            self.press(action)
        for proposal in (b"live", b"slide 4 0 3 3", b"guest-move"):
            self.desk.request(proposal)
            self.emit.assert_called_once_with("denied")
            self.emit.reset_mock()
        self.assertEqual(self.desk.view, "live")
        revision = self.desk.revision
        self.press("trackpad")
        self.desk.input(f"{revision} slide 5 0 3 3".encode())
        self.assertEqual(self.desk.view, "trackpad")
        self.assertIsNone(self.desk.input_frame)
        self.assertEqual(self.sent, ["screendump"] * 3)
        self.worker.assert_not_called()

    def test_live_malformed_or_out_of_range_motion_cannot_be_followed_by_another_move(self):
        self.begin_watch()
        for command in ("slide 0 0", "slide -458 0", "slide 0 323", "slide 3 -0",
                        "slide 00 1", "slide +1 0", "slide 1.0 -1", "slide 2 1 2"):
            with self.subTest(command=command):
                self.arm_input("trackpad")
                frame = self.arm_input("live")
                self.press(f"{command} {frame} {frame}")
                self.press(f"slide 45 0 {frame} {frame}")
                self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_live_motion_rechecks_the_binding_and_deadline_after_planning(self):
        self.begin_watch()
        for obj, field, value in ((self.desk, "generation", 2), (self.desk.guest, "incarnation", "replacement"),
                                  (self.desk, "operator", "other"), (self, "live", False),
                                  (self, "clock", None)):
            with self.subTest(field=field):
                self.arm_input("trackpad")
                frame = self.arm_input("live")

                def changed(*args):
                    result = self.plan(*args)
                    setattr(obj, field, self.clock + INPUT_FRAME_MS if field == "clock" else value)
                    return result

                with patch.object(obj, field, getattr(obj, field)), patch.object(self.desk.guest, "planner", changed):
                    self.press(f"slide -5 1 {frame} {frame}")
                self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_live_motion_stops_on_refusal_and_monitor_loss_remains_fatal(self):
        self.begin_live()
        with patch.object(self.desk.guest, "planner", side_effect=subprocess.TimeoutExpired("planner", 5)):
            self.press("slide 12 0 3 3")
        self.assertEqual(self.desk.view, "watch")
        self.assertIsNone(self.desk.input_frame)
        self.arm_input("trackpad")
        frame = self.arm_input("live")
        self.desk.guest.monitor.execute.side_effect = MonitorError("QMP timeout")
        with self.assertRaisesRegex(MonitorError, "QMP timeout"):
            self.press(f"slide 12 0 {frame} {frame}")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_trackpad_spends_one_fresh_displayed_frame_without_recording_motion(self):
        history = self.record_session()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        self.begin_watch()
        self.press("trackpad")
        self.press("shown 1")
        self.press("click left 1")
        self.advance_watch(250)
        self.press("move 1 0 2")
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.press("shown 2")
        revision = self.desk.revision
        snapshot = self.desk.snapshot(plan).split("|")
        self.press("move -123 67 2")
        snapshot[0], snapshot[8] = str(revision + 1), "pending"
        self.assertEqual(self.desk.snapshot(plan).split("|"), snapshot)
        self.desk.input(f"{revision} click right 2".encode())
        self.press("shown 2")
        self.press("click right 2")
        self.assertEqual(self.sent, ["screendump", "screendump", ("move", -123, 67)])
        self.advance_watch(250)
        self.press("shown 3")
        self.assertEqual(self.desk.snapshot(plan).split("|")[8], "Sent movement")
        self.desk.input(f"{revision} move -123 67 3".encode())
        self.press("click right 3")
        self.assertEqual(self.sent[-3:], ["screendump", ("right", True), ("right", False)])
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_scroll_spends_one_revision_and_never_accumulates_a_burst(self):
        history = self.record_session()
        self.begin_watch()
        self.press("trackpad")
        self.press("shown 1")
        self.press("scroll down 1")
        self.advance_watch(250)
        self.press("scroll up 2")
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.press("shown 2")
        revision = self.desk.revision
        for action in ("scroll down", "scroll down", "scroll up", "click left", "move 5 5"):
            self.desk.input(f"{revision} {action} 2".encode())
        self.assertEqual(self.desk.revision, revision + 1)
        self.assertEqual(self.sent, ["screendump"] * 2 + [("wheel-down", True), ("wheel-down", False)])
        self.press("shown 2")
        self.press("scroll up 2")
        self.advance_watch(250)
        self.press("shown 3")
        self.desk.input(f"{revision} scroll down 3".encode())
        self.assertEqual(self.desk.input_notice, "Sent scroll down")
        self.press("scroll up 3")
        self.assertEqual(self.desk.input_notice, "Sent scroll up")
        self.assertEqual(self.sent[4:], ["screendump", ("wheel-up", True), ("wheel-up", False)])
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_expired_refused_and_interrupted_scroll_cannot_reach_a_new_frame(self):
        self.begin_watch()
        frame = self.arm_input("trackpad")
        self.clock += INPUT_FRAME_MS
        self.press(f"scroll up {frame}")
        self.assertEqual(self.desk.input_notice, "Mouse input refused")
        self.advance_watch(250)
        self.press("shown 3")
        with patch.object(self.desk.guest, "planner", side_effect=subprocess.TimeoutExpired("planner", 5)):
            self.press("scroll down 3")
        self.press("scroll down 3")
        self.advance_watch(250)
        self.press("shown 4")
        old = self.desk.revision
        self.press("done")
        self.arm_input("trackpad")
        self.desk.input(f"{old} scroll up 5".encode())
        self.assertEqual(self.sent, ["screendump"] * 5)

    def test_trackpad_rejects_other_views_and_noncanonical_gestures(self):
        self.begin_watch()
        for view in ("watch", "keys", "typing"):
            if view != "watch":
                self.arm_input(view)
            self.press(f"move 4 -3 {self.desk.captures}")
            self.press(f"click left {self.desk.captures}")
            self.press(f"scroll down {self.desk.captures}")
            self.assertEqual(self.desk.view, view)
            self.press("done")
        frame = self.arm_input("trackpad")
        revision = self.desk.revision
        for gesture in ("move 0 0", "move -0 1", "move +3 1", "move 2 04", "move -458 0",
                        "move 1 323", "move 1 1 ", "move 9", "move 1.5 2", "click middle",
                        "click DOWN", "click left 2", "tap enter", "press 1", "freeze",
                        "scroll", "scroll left", "scroll down 1", "scroll Up", "scroll  up",
                        "wheel-up", "scroll up ", "click wheel-up", "typing", "keys", "pause", "end"):
            self.press(f"{gesture} {frame}")
        for gesture in ("click left", "move 1 -1", "scroll up"):
            for suffix in ("", " 1", f" 0{frame}", f" {frame + 1}", f" {frame} "):
                self.press(gesture + suffix)
        for action in ("keys", "typing", "tap up", "freeze", "end", f"press 1 {frame} 97 0"):
            self.press(action)
        self.assertEqual(self.desk.view, "trackpad")
        self.assertEqual(self.desk.revision, revision)
        self.assertEqual(self.sent, ["screendump"] * frame)
        self.press(f"move -457 322 {frame}")
        self.assertEqual(self.sent[-1], ("move", -457, 322))

    def test_trackpad_honors_done_during_open_and_after_a_click_but_never_replays_it(self):
        self.begin_watch()
        revision = self.desk.revision
        self.press("trackpad")
        self.desk.input(f"{revision} done".encode())
        self.assertEqual(self.desk.view, "watch")
        self.arm_input("trackpad")
        revision = self.desk.revision
        click = f"{revision} click left 2".encode()
        self.desk.input(click)
        self.desk.input(click)
        self.desk.input(f"{revision} done".encode())
        self.assertEqual(self.desk.view, "watch")
        self.arm_input("trackpad")
        self.desk.input(click)
        self.desk.input(f"{revision} done".encode())
        self.assertEqual(self.desk.view, "trackpad")
        self.assertEqual(self.sent, ["screendump"] * 2 + [("left", True), ("left", False), "screendump"])

    def test_trackpad_rechecks_subject_state_and_deadline_after_pointer_lookup(self):
        self.begin_watch()
        self.arm_input("trackpad")
        monitor = self.desk.guest.monitor
        execute = monitor.execute.side_effect
        for obj, field, value in ((self, "clock", None), (self, "live", False), (self, "state", "paused"),
                                  (self.desk, "generation", 2), (self.desk.guest, "incarnation", "other"),
                                  (self.desk, "operator", "replacement"), (self.desk, "view", "keys")):
            with self.subTest(field=field):
                def delayed(command, arguments=None):
                    result = execute(command, arguments)
                    if command == "query-mice":
                        setattr(obj, field, self.clock + INPUT_FRAME_MS if field == "clock" else value)
                    return result

                with patch.object(obj, field, getattr(obj, field)), patch.object(monitor, "execute", delayed):
                    self.press(f"click left {self.desk.captures}")
                self.assertEqual(self.desk.input_notice, "Mouse input refused")
                self.assertEqual(self.sent, ["screendump"] * self.desk.captures)
                self.advance_watch(250)
                self.press(f"shown {self.desk.captures}")

    def test_trackpad_does_not_expose_pointer_operations_to_a_pipe_or_model(self):
        for request in (b"trackpad", b"guest-move", b"guest-click", b"move 2 3 4", b"click left 2",
                        b"guest-scroll", b"scroll up 2", b"wheel-down", b"drag", b"guest-drag", b"drop 5 8 2",
                        b"pull", b"guest-live-drag", b"carry 3 4 5 5", b"release"):
            self.desk.request(request)
            self.emit.assert_called_once_with("denied")
            self.emit.reset_mock()
        model = self.local_assistant()
        for operation in ("guest-move", "guest-click", "guest-scroll", "scroll down", "guest-drag", "drop",
                          "pull", "guest-live-drag", "carry", "release"):
            model.poll.return_value = operation
            self.press("ask Use the mouse")
            self.desk.poll_model()
            self.assertIsNone(self.desk.review)
        model.reset_mock()
        self.begin_watch()
        self.arm_input("trackpad")
        self.press("ask Click here")
        self.press("move 8 9 2")
        self.assertEqual(self.sent[-1], ("move", 8, 9))
        self.assertFalse(model.mock_calls)
        self.emit.assert_not_called()
        self.worker.assert_not_called()

    def test_trackpad_requires_a_confirmed_release_after_a_successful_press(self):
        self.begin_watch()
        self.arm_input("trackpad")
        monitor = self.desk.guest.monitor
        execute = monitor.execute.side_effect

        def fail_release(command, arguments=None):
            if command == "input-send-event" and not arguments["events"][0]["data"]["down"]:
                raise CommandError("declined")
            return execute(command, arguments)

        monitor.execute.side_effect = fail_release
        with self.assertRaisesRegex(MonitorError, "release"):
            self.press("click left 2")
        self.assertEqual(self.sent, ["screendump", "screendump", ("left", True)])

    def arm_typing(self):
        return self.arm_input("typing")

    def arm_compose(self):
        self.arm_typing()
        return self.switch_layout("compose", "compose")

    def switch_layout(self, command, view):
        self.press(f"{command} {self.desk.captures}")
        self.assertEqual(self.desk.view, view)
        self.advance_watch(250)
        self.press(f"shown {self.desk.captures}")
        return self.desk.captures

    def test_composition_is_private_and_restarts_the_sequence_on_each_switch(self):
        history = self.record_session()
        self.begin_watch()
        frame = self.arm_compose()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        initial = self.desk.snapshot(plan)
        self.press(f"glyph 1 {frame} 233")
        self.press(f"glyph 2 {frame} 209")
        self.assertEqual(self.desk.snapshot(plan), initial)
        self.advance_watch(250)
        self.press("shown 4")
        self.press("glyph 3 4 34")
        self.switch_layout("standard", "typing")
        self.press("press 1 5 13 0")
        self.assertEqual(self.sent[3:], [("apostrophe", "e"), ("shift", "grave_accent", "shift", "n"),
                                         "screendump", ("shift", "apostrophe", "spc"), "screendump", ("ret",)])
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_composition_requires_its_own_fresh_frame_and_matching_mode(self):
        self.begin_watch()
        self.arm_typing()
        self.press("compose 2")
        self.press("glyph 1 2 233")
        self.assertTrue(self.desk.typing_stopped)
        frame = self.arm_typing()
        self.press(f"glyph 1 {frame} 233")
        self.assertTrue(self.desk.typing_stopped)
        frame = self.arm_typing()
        self.clock += INPUT_FRAME_MS
        self.press(f"compose {frame}")
        self.assertTrue(self.desk.typing_stopped)
        frame = self.arm_compose()
        self.press(f"standard {frame}")
        self.press(f"press 1 {frame} 13 0")
        self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_a_gap_replay_wrong_mode_or_bad_character_stops_the_word(self):
        self.begin_watch()
        for invalid in ("glyph 1 {} 233", "glyph 3 {} 233", "glyph 2 1 233", "glyph 2 {} 0233",
                        "glyph 2 {} 233 0", "glyph 2 {} 13", "glyph 2 {} 937", "glyph 2 {} 233 233",
                        "press 2 {} 13 0", "position 2 {} 4 0", "level3 2 {} 4 1", "physical {}"):
            with self.subTest(invalid=invalid):
                frame = self.arm_compose()
                self.press(f"glyph 1 {frame} 233")
                count = len(self.sent)
                self.press(invalid.format(frame))
                self.press(f"glyph 2 {frame} 98")
                self.assertEqual(self.desk.view, "watch")
                self.assertTrue(self.desk.typing_stopped)
                self.assertEqual(len(self.sent), count)

    def test_composition_rechecks_the_operator_guest_and_frame_before_both_strokes(self):
        self.begin_watch()
        for target, field, value in ((self.desk, "operator", "other"), (self.desk.guest, "incarnation", "new"),
                                     (self, "live", False), (self, "clock", None)):
            with self.subTest(field=field):
                frame = self.arm_compose()

                def delayed(*args):
                    setattr(target, field, self.clock + INPUT_FRAME_MS if field == "clock" else value)
                    return self.plan(*args)

                with patch.object(target, field, getattr(target, field)), patch.object(self.desk.guest, "planner", delayed):
                    self.press(f"glyph 1 {frame} 233")
                self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def select_positions(self, command="physical"):
        expected = self.desk.captures + 1
        actual = self.switch_layout(command, "altgr" if command == "altgr" else "physical")
        self.assertEqual(actual, expected)
        return expected

    def arm_altgr(self):
        self.arm_typing()
        self.select_positions()
        return self.select_positions("altgr")

    def test_altgr_keeps_one_ordered_sequence_private_and_disables_on_request(self):
        history = self.record_session()
        self.begin_watch()
        self.arm_altgr()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        initial = self.desk.snapshot(plan)
        self.press("position 1 4 20 0")
        self.press("level3 2 4 20 0")
        self.press("level3 3 4 8 1")
        self.assertEqual(self.desk.snapshot(plan), initial)
        self.advance_watch(250)
        self.press("shown 5")
        self.press("position 4 5 8 0")
        old = self.desk.revision
        self.select_positions("plain")
        self.desk.input(f"{old} level3 5 5 8 0".encode())
        self.press("position 1 6 20 1")
        self.press("level3 2 6 20 0")
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent[4:], [("q",), ("alt_r", "q"), ("alt_r", "shift", "e"),
                                         "screendump", ("e",), "screendump", ("shift", "q")])
        self.assertFalse(read_history(history).entries)
        self.emit.assert_not_called()
        self.worker.assert_not_called()

    def test_altgr_requires_the_physical_row_and_a_fresh_switch_frame(self):
        self.begin_watch()
        self.press("altgr 1")
        self.assertEqual(self.desk.view, "watch")
        for invalid in ("altgr {}", "level3 1 {} 20 0", "plain {}"):
            number = self.arm_typing()
            self.press(invalid.format(number))
            self.assertTrue(self.desk.typing_stopped)
        for invalid in ("altgr", "altgr 1", "altgr 0{}", "altgr {} extra", "plain {}", "level3 1 {} 20 0"):
            self.arm_typing()
            number = self.select_positions()
            self.press(invalid.format(number))
            self.assertTrue(self.desk.typing_stopped)
        self.arm_typing()
        number = self.select_positions()
        self.clock += INPUT_FRAME_MS
        self.press(f"altgr {number}")
        self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_altgr_switch_needs_a_new_image_and_honors_a_late_exit(self):
        self.begin_watch()
        for first in ("level3 1 {} 20 0", "position 1 {} 20 0", "done", "missed"):
            self.arm_typing()
            number = self.select_positions()
            prior = self.desk.revision
            self.press(f"altgr {number}")
            self.assertIsNone(self.desk.input_frame)
            if first in ("done", "missed"):
                self.desk.input(f"{prior} {first}".encode())
            else:
                self.press(first.format(number))
            self.assertEqual(self.desk.view, "watch")
            self.assertEqual(self.desk.typing_stopped, first != "done")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_altgr_blocks_enter_after_replay_bad_position_or_wrong_key_representation(self):
        self.begin_watch()
        for invalid in ("level3 1 {} 8 0", "level3 3 {} 20 0", "level3 2 1 20 0", "level3 2 {} 40 0",
                        "level3 2 {} 230 0", "level3 2 {} 20 2", "level3 2 {} 04 0", "press 2 {} 13 0",
                        "altgr {}", "plain 1", "level3", ""):
            with self.subTest(invalid=invalid):
                frame = self.arm_altgr()
                rev = self.desk.revision
                self.press(f"position 1 {frame} 4 0")
                count = len(self.sent)
                self.desk.input(f"{rev} {invalid.format(frame)}".encode() if invalid else b"")
                self.desk.input(f"{rev} position 3 {frame} 40 0".encode())
                self.assertEqual(self.desk.view, "watch")
                self.assertTrue(self.desk.typing_stopped)
                self.assertEqual(len(self.sent), count)

    def test_altgr_checks_guest_and_frame_after_planning_and_stops_on_withdrawal(self):
        self.begin_watch()
        for target, field, value in ((self.desk, "operator", "other"), (self.desk.guest, "incarnation", "new"),
                                     (self, "live", False), (self, "clock", None)):
            with self.subTest(field=field):
                frame = self.arm_altgr()

                def delayed(*args):
                    setattr(target, field, self.clock + INPUT_FRAME_MS if field == "clock" else value)
                    return self.plan(*args)

                with patch.object(target, field, getattr(target, field)), patch.object(self.desk.guest, "planner", delayed):
                    self.press(f"level3 1 {frame} 20 0")
                self.assertTrue(self.desk.typing_stopped)
        frame = self.arm_altgr()
        self.desk.registration = Mock()
        self.desk.registration.current.return_value = False
        self.desk.check_registration()
        self.press(f"level3 1 {frame} 20 0")
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_physical_keys_restart_the_sequence_and_leave_no_keyboard_record(self):
        history = self.record_session()
        self.begin_watch()
        self.press("physical 1")
        self.assertEqual(self.desk.view, "watch")
        self.arm_typing()
        self.press("press 1 2 121 0")
        old = self.desk.revision
        self.select_positions()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        initial = self.desk.snapshot(plan)
        self.desk.input(f"{old} press 2 2 13 0".encode())
        self.press("position 1 3 29 0")
        self.press("position 2 3 100 1")
        self.assertEqual(self.desk.snapshot(plan), initial)
        self.advance_watch(250)
        self.press("shown 4")
        self.press("position 3 4 27 0")  # USB X, not the Escape symbol.
        self.press("done")
        self.assertEqual(self.desk.view, "watch")
        self.arm_typing()
        self.press("press 1 5 121 0")
        self.assertEqual(self.sent, ["screendump", "screendump", ("y",), "screendump",
                                     ("z",), ("shift", "less"), "screendump", ("x",), "screendump", ("y",)])
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_physical_selection_needs_a_current_confirmed_typing_frame(self):
        self.begin_watch()
        self.press("typing")
        self.press("physical 1")
        self.assertTrue(self.desk.typing_stopped)
        for choice in ("physical", "physical 0", "physical 01", "physical 1", "physical {}"):
            with self.subTest(choice=choice):
                number = self.arm_typing()
                if "{}" in choice:
                    self.clock += INPUT_FRAME_MS
                self.press(choice.format(number))
                self.assertEqual(self.desk.view, "watch")
                self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_switching_layout_blocks_a_racing_key_or_a_late_focus_loss(self):
        self.begin_watch()
        for exit_action in ("done", "missed", "position"):
            frame = self.arm_typing()
            revision = self.desk.revision
            self.press(f"physical {frame}")
            self.assertIsNone(self.desk.input_frame)
            if exit_action == "position":
                self.press(f"position 1 {frame} 40 0")
            else:
                self.desk.input(f"{revision} {exit_action}".encode())
            self.assertEqual(self.desk.view, "watch")
            self.assertEqual(self.desk.typing_stopped, exit_action != "done")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_physical_and_symbolic_key_lines_cannot_mix_or_retry(self):
        self.begin_watch()
        frame = self.arm_typing()
        self.press(f"position 1 {frame} 40 0")
        self.assertTrue(self.desk.typing_stopped)
        for invalid in ("press 1 {} 13 0", "position 1 {} 41 0", "position 1 {} 4 2", "position 1 {} 04 0",
                        "position 2 {} 40 0", "position 1 1 40 0", "position", "physical {}", ""):
            with self.subTest(invalid=invalid):
                self.arm_typing()
                frame = self.select_positions()
                revision = self.desk.revision
                self.desk.input(f"{revision} {invalid.format(frame)}".encode() if invalid else b"")
                self.desk.input(f"{revision} position 1 {frame} 40 0".encode())
                self.assertTrue(self.desk.typing_stopped)
                self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_physical_press_cannot_outlive_its_frame_or_person(self):
        self.begin_watch()
        for target, field, value in ((self.desk, "operator", "other"), (self.desk.guest, "incarnation", "new"),
                                     (self, "live", False), (self, "clock", None)):
            with self.subTest(field=field):
                self.arm_typing()
                frame = self.select_positions()

                def delayed(*args):
                    setattr(target, field, self.clock + INPUT_FRAME_MS if field == "clock" else value)
                    return self.plan(*args)

                with patch.object(target, field, getattr(target, field)), patch.object(self.desk.guest, "planner", delayed):
                    self.press(f"position 1 {frame} 40 0")
                    self.assertEqual(self.desk.view, "watch")
                self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * self.desk.captures)

    def test_a_change_to_symbol_mode_during_planning_cannot_reinterpret_a_position(self):
        self.begin_watch()
        self.arm_typing()
        self.select_positions()

        def changed(*args):
            self.desk.view = "typing"
            return self.plan(*args)

        with patch.object(self.desk.guest, "planner", changed):
            self.press("position 1 3 40 0")
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * 3)

    def test_replay_and_inventory_withdrawal_stop_physical_typing(self):
        self.begin_watch()
        self.arm_typing()
        self.select_positions()
        self.press("position 1 3 4 0")
        self.press("position 1 3 4 0")
        self.press("position 2 3 40 0")
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)
        self.arm_typing()
        self.select_positions()
        self.desk.registration = Mock()
        self.desk.registration.current.return_value = False
        self.desk.check_registration()
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)
        self.assertEqual(self.sent, ["screendump"] * 3 + [("a",)] + ["screendump"] * 2)

    def test_typing_keeps_order_across_frames_without_publishing_the_keys(self):
        history = self.record_session()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        self.begin_watch()
        self.arm_typing()
        revision = self.desk.revision
        before = self.desk.snapshot(plan)
        self.press("press 1 2 97 1")
        self.press("press 2 2 98 0")
        self.assertEqual(self.desk.snapshot(plan), before)
        self.advance_watch(250)
        self.press("press 3 2 99 0")  # The previous frame is still on screen.
        self.press("shown 3")
        self.press("press 4 3 13 0")
        self.assertEqual(self.desk.revision, revision)
        self.assertEqual(self.sent, ["screendump", "screendump", ("shift", "a"), ("b",),
                                     "screendump", ("c",), ("ret",)])
        self.assertFalse(read_history(history).entries)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_typing_disarms_on_replay_gap_wrong_frame_or_lost_key_before_enter(self):
        self.begin_watch()
        for invalid in ("press 1 {} 97 0", "press 3 {} 98 0", "press 2 1 98 0",
                        "press 2 {} 27 0", "press 2 {} 98 2", "press", "missed", ""):
            with self.subTest(invalid=invalid):
                frame = self.arm_typing()
                revision = self.desk.revision
                self.press(f"press 1 {frame} 97 0")
                self.assertEqual(self.sent[-1], ("a",))
                count = len(self.sent)
                # An overlong line is delivered as an empty message by Lines.
                self.desk.input(f"{revision} {invalid.format(frame)}".encode() if invalid else b"")
                self.desk.input(f"{revision} press 2 {frame} 13 0".encode())
                self.press(f"press 3 {frame} 13 0")
                self.assertEqual(len(self.sent), count)
                self.assertEqual(self.desk.view, "watch")
                self.assertTrue(self.desk.typing_stopped)

    def test_sustained_typing_services_a_due_capture_between_pipe_reads(self):
        frame = self.begin_watch()
        self.arm_typing()
        revision = self.desk.revision
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        self.desk.pipe = "closed"
        ui, buttons = os.pipe()
        with os.fdopen(ui, "rb") as display, os.fdopen(buttons, "wb", buffering=0) as presses:
            presses.write(b"ready\n")

            def start():
                # More than one bounded read. Back closes the viewer before
                # the loop could service an idle timer after this burst.
                self.clock += 250
                presses.write(b"".join(f"{revision} press {n} 2 97 0\n".encode() for n in range(1, 21))
                              + f"{revision} back\n".encode())

            self.desk.start = start
            self.desk.guest.process.poll.side_effect = lambda: 0 if self.desk.view == "desk" else None
            self.desk.guest.process.returncode = 0
            control(self.desk, Mock(stdout=display), frame.parent.parent / "panel", plan)
        self.assertEqual(self.sent.count(("a",)), 20)
        self.assertEqual(self.sent.count("screendump"), 3)
        self.assertEqual(self.desk.view, "desk")

    def test_typing_needs_a_new_frame_and_honors_a_late_done_after_open(self):
        self.begin_watch()
        self.press("typing")
        self.press("shown 1")
        self.press("press 1 1 97 0")
        self.assertEqual(self.desk.view, "watch")
        for exit_action in ("missed", "done"):
            revision = self.desk.revision
            self.press("typing")
            self.desk.input(f"{revision} {exit_action}".encode())
            self.assertEqual(self.desk.view, "watch")
            self.assertEqual(self.desk.typing_stopped, exit_action == "missed")
        self.assertEqual(self.sent, ["screendump"])

    def test_repainting_an_expired_typing_frame_cannot_enable_enter(self):
        self.begin_watch()
        self.arm_typing()
        self.clock += INPUT_FRAME_MS
        self.press("shown 2")
        with patch.object(self.desk.guest, "type_key") as send:
            self.press("press 1 2 97 0")
            self.press("press 2 2 13 0")
            send.assert_not_called()
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)

    def test_typing_does_not_survive_withdrawal_or_reuse_of_the_same_window(self):
        self.desk.registration = Mock()
        self.desk.registration.current.return_value = False
        self.begin_watch()
        self.arm_typing()
        old = self.desk.revision
        self.desk.observe()
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)
        frame = self.arm_typing()
        self.desk.input(f"{old} press 1 {frame} 13 0".encode())
        self.assertEqual(self.sent, ["screendump"] * frame)
        self.press(f"press 1 {frame} 97 0")
        self.assertEqual(self.sent[-1], ("a",))

    def test_typing_guard_stops_the_batch_if_the_display_or_guest_changes_during_planning(self):
        self.begin_watch()
        for obj, field, value in ((self, "clock", None), (self, "state", "paused"),
                                  (self, "live", False), (self.desk.guest, "incarnation", "replacement")):
            with self.subTest(field=field):
                frame = self.arm_typing()
                revision = self.desk.revision

                def slow(*args):
                    answer = self.plan(*args)
                    setattr(obj, field, self.clock + INPUT_FRAME_MS if field == "clock" else value)
                    return answer

                with patch.object(obj, field, getattr(obj, field)), patch.object(self.desk.guest, "planner", slow):
                    self.press(f"press 1 {frame} 97 0")
                self.desk.input(f"{revision} press 2 {frame} 13 0".encode())
                self.assertEqual(self.desk.view, "watch")
                self.assertTrue(self.desk.typing_stopped)
                self.assertEqual(self.sent, ["screendump"] * frame)

    def test_typing_is_never_a_pipe_or_model_operation(self):
        for request in (b"typing", b"guest-type", b"press 1 2 97 0", b"physical 2", b"position 1 2 4 0",
                        b"altgr 3", b"plain 4", b"level3 1 4 20 0", b"compose 2", b"standard 3", b"glyph 1 3 233"):
            self.desk.request(request)
            self.emit.assert_called_once_with("denied")
            self.emit.reset_mock()
        model = self.local_assistant()
        for action in ("guest-type", "physical", "position", "altgr", "plain", "level3", "compose", "standard", "glyph"):
            model.poll.return_value = action
            self.press("ask Type a letter")
            self.desk.poll_model()
            self.assertIsNone(self.desk.review)
        model.reset_mock()
        self.begin_watch()
        self.arm_typing()
        self.press("press 1 2 97 0")
        self.press("ask pause")
        self.assertEqual(self.sent[-1], ("a",))
        self.assertFalse(model.mock_calls)
        self.worker.assert_not_called()
        self.emit.assert_not_called()

    def test_typed_key_refusal_disarms_but_lost_monitor_is_fatal(self):
        self.begin_watch()
        monitor = self.desk.guest.monitor
        execute = monitor.execute.side_effect

        def fail(command, arguments=None):
            if command == "input-send-event":
                raise failure
            return execute(command, arguments)

        monitor.execute.side_effect = fail
        self.arm_typing()
        failure = CommandError("declined")
        self.press("press 1 2 97 0")
        self.assertEqual(self.desk.view, "watch")
        self.assertTrue(self.desk.typing_stopped)
        self.arm_typing()
        failure = MonitorError("disconnected")
        with self.assertRaisesRegex(MonitorError, "disconnected"):
            self.press("press 1 3 97 0")
        self.assertEqual(self.sent, ["screendump"] * 3)

    def test_watch_requires_one_exact_ack_per_frame_without_queuing(self):
        frame = self.begin_watch()
        revision = self.desk.revision
        first = frame.read_bytes()
        self.desk.input(f"{revision - 1} shown 1".encode())
        for request in (b"shown 1", b"freeze", b"status"):
            self.desk.request(request)
            self.emit.assert_called_with("denied")
            self.emit.reset_mock()
        for action in ("shown 2", "shown 01", "missing 2", "refresh"):
            self.press(action)
        self.advance_watch(250)
        self.assertEqual(frame.read_bytes(), first)
        self.press("shown 1")
        self.advance_watch(249)
        self.assertEqual(frame.read_bytes(), first)
        self.press("shown 1")  # A repeat must not postpone the due frame.
        self.advance_watch(1)
        self.assertNotEqual(frame.read_bytes(), first)
        self.press("shown 1")
        self.press("missing 1")
        self.advance_watch(750)
        self.assertEqual(self.desk.view, "watch")
        self.assertEqual(self.desk.revision, revision)
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.press("shown 2")
        self.press("missing 2")
        self.advance_watch(250)
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.assertEqual(self.desk.view, "unavailable")
        self.assertFalse(frame.exists())

    def test_freeze_retains_one_still_and_back_disarms_a_due_capture(self):
        frame = self.begin_watch()
        original = frame.read_bytes()
        revision = self.desk.revision
        self.press("shown 1")
        self.press("freeze")
        self.advance_watch(WATCH_TIMEOUT_MS)
        self.assertEqual(self.desk.view, "preview")
        self.assertEqual(frame.read_bytes(), original)
        self.press("watch")
        self.desk.input(f"{revision} shown 1".encode())
        self.advance_watch(250)
        self.press("shown 1")
        self.press("back")
        self.advance_watch(250)
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())
        self.assertEqual(self.sent, ["screendump"])

    def test_watch_expires_without_a_paint_and_cannot_be_revived(self):
        frame = self.begin_watch()
        self.advance_watch(WATCH_TIMEOUT_MS)
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())
        self.press("preview")
        self.press("watch")
        self.clock += WATCH_TIMEOUT_MS  # An ACK arrives before the timeout poll.
        self.press("shown 2")
        self.advance_watch(250)
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())
        self.assertEqual(self.sent, ["screendump"] * 2)

    def test_watch_cannot_follow_a_replaced_guest_or_generation(self):
        frame = self.install_screen()
        self.press("preview")
        self.desk.guest.incarnation = "replacement"
        self.press("watch")
        self.assertNotEqual(self.desk.view, "watch")
        self.press("back")
        self.press("preview")
        self.press("watch")
        self.press("shown 2")
        self.desk.generation += 1
        self.advance_watch(250)
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())
        self.assertEqual(self.sent, ["screendump"] * 2)

    def test_watch_rechecks_the_subject_before_publication(self):
        def replace():
            if len(self.sent) == 2:
                self.desk.guest.incarnation = "replacement"

        frame = self.begin_watch(replace)
        self.press("shown 1")
        self.advance_watch(250)
        self.assertEqual(self.sent, ["screendump"] * 2)
        self.assertEqual(self.desk.view, "unavailable")
        self.assertFalse(list(frame.parent.iterdir()))

    def test_watch_stops_on_lost_display_or_external_pause(self):
        frame = self.begin_watch()
        self.press("shown 1")
        self.live = False
        self.advance_watch(250)
        self.assertFalse(frame.exists())
        self.live = True
        self.press("preview")
        self.press("watch")
        self.press("shown 2")
        self.state = "paused"
        self.desk.observe()
        self.advance_watch(250)
        self.assertEqual(self.desk.view, "desk")
        self.assertFalse(frame.exists())
        self.press("preview")
        self.press("watch")
        self.assertEqual(self.desk.view, "preview")
        self.assertEqual(self.sent, ["screendump"] * 3)

    def test_watch_recovers_from_planner_timeout_but_not_broken_qmp(self):
        frame = self.begin_watch()
        self.press("shown 1")
        with patch.object(self.desk.guest, "planner", side_effect=subprocess.TimeoutExpired("planner", 5)):
            self.advance_watch(250)
        self.assertEqual(self.desk.view, "unavailable")
        self.assertFalse(frame.exists())
        self.press("refresh")
        self.press("watch")
        self.press("shown 2")
        self.desk.guest.monitor.execute.side_effect = MonitorError("QMP timeout")
        with self.assertRaisesRegex(MonitorError, "QMP timeout"):
            self.advance_watch(250)
        self.assertFalse(frame.exists())

    def proposal(self, command):
        self.desk.request(command)
        self.clock += 500

    def saved_guest(self):
        self.desk.saved = self.desk.guest.persistent = True
        self.desk.guest.monitor.execute.side_effect = lambda op: (
            {"status": self.state} if op == "query-status" else self.sent.append(op)
        )

    def record_session(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "Reviews"
        context = recording(path, "pipe")
        self.desk.recorder = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.desk.target = self.desk.recorder.history.guest

        def authorize(*args, on_receipt=None):
            return on_receipt is None or on_receipt("a" * 32)

        self.worker.side_effect = authorize
        return path

    def test_guest_report_preserves_the_pending_review_and_its_history(self):
        history = self.record_session()
        self.proposal(b"pause")
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        initial = self.desk.snapshot(plan)
        self.assertEqual(len(initial.split("|")), 16)
        review = self.desk.review
        self.assertIsNotNone(review)
        pending = history.read_bytes()
        self.desk.guest.witness = Mock(report="shell")
        self.assertEqual(self.desk.snapshot(plan), initial + "|-|shell")
        self.desk.guest.witness.report = "halted"
        self.assertEqual(self.desk.snapshot(plan), initial + "|-|halted")
        self.assertIs(self.desk.review, review)
        self.assertEqual(history.read_bytes(), pending)
        self.worker.assert_not_called()
        self.emit.assert_not_called()
        self.assertEqual(self.sent, [])
        self.press("allow")
        self.assertEqual(self.sent, ["stop"])
        self.assertNotIn(b"halted", history.read_bytes())

    def test_guest_report_extends_the_stream_record_only_for_known_codes(self):
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        self.desk.stream = True
        self.desk.guest.stream_status = "stream"
        initial = self.desk.snapshot(plan)
        self.assertEqual(initial.split("|")[16:], ["stream"])
        self.desk.guest.witness = Mock(report="halted|end")
        self.assertEqual(self.desk.snapshot(plan), initial)
        self.desk.guest.witness.report = "workspace"
        self.assertEqual(self.desk.snapshot(plan), initial + "|workspace")

    def test_history_records_expiry_disconnect_and_cancellation_without_admission(self):
        path = self.record_session()
        self.proposal(b"pause")
        self.clock += REVIEW_MS
        self.press("allow")
        self.proposal(b"pause")
        self.press("end")
        self.press("deny")
        self.proposal(b"status")
        self.desk.pipe = "closed"
        self.desk.cancel("Request cancelled. Input closed.")
        self.assertEqual([r.decision for r in read_history(path).entries], ["expired", "cancelled", "cancelled"])
        self.worker.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_history_distinguishes_admission_from_provider_refusal(self):
        path = self.record_session()
        self.proposal(b"pause")
        self.live = False
        self.press("allow")
        entry, = read_history(path).entries
        self.assertEqual((entry.decision, entry.tag, entry.outcome), ("allowed", "a" * 32, "blocked"))
        self.assertEqual(self.sent, [])

    def test_failed_receipt_write_prevents_dispatch_and_keeps_manual_controls(self):
        path = self.record_session()
        self.proposal(b"pause")
        original = self.desk.recorder._append

        def write(line):
            if line.startswith("receipt "):
                raise OSError("full")
            original(line)

        with patch.object(self.desk.recorder, "_append", write), redirect_stderr(StringIO()):
            self.press("allow")
        self.assertTrue(self.desk.history_failed)
        self.assertEqual(self.sent, [])
        self.assertIsNone(read_history(path).entries[0].tag)
        self.proposal(b"pause")
        self.assertIsNone(self.desk.review)
        self.press("pause")
        self.assertEqual(self.sent, ["stop"])

    def test_failed_result_write_cannot_claim_success_in_history_or_replay_the_action(self):
        path = self.record_session()
        self.proposal(b"pause")
        original = self.desk.recorder._append

        def write(line):
            if line == "completed":
                raise OSError("full")
            original(line)

        with patch.object(self.desk.recorder, "_append", write), redirect_stderr(StringIO()):
            self.press("allow")
        self.emit.assert_called_once_with("completed", action="pause")
        self.assertEqual(read_history(path).entries[0].outcome, "unconfirmed")
        self.assertTrue(self.desk.history_failed)
        self.proposal(b"resume")
        self.press("allow")
        self.assertEqual(self.sent, ["stop"])
        self.press("resume")
        self.assertEqual(self.sent, ["stop", "cont"])

    def test_power_request_does_not_mean_the_saved_guest_stopped(self):
        self.saved_guest()
        path = self.record_session()
        self.proposal(b"shutdown")
        self.press("allow")
        self.assertEqual(read_history(path).entries[0].outcome, "requested")
        self.assertEqual(self.desk.state, "running")

    def test_saved_shutdown_requests_power_without_reporting_a_stop(self):
        self.saved_guest()
        self.proposal(b"shutdown")
        self.press("force")
        self.assertFalse(self.desk.review.force)
        self.press("allow")
        self.assertEqual(self.sent, ["system_powerdown"])
        self.assertEqual(self.desk.state, "running")
        self.emit.assert_called_once_with("requested", action="shutdown")
        forged = self.desk.proposal("shutdown", "agent", force=True)
        self.assertFalse(self.desk.dispatch(forged))
        self.assertEqual(self.sent, ["system_powerdown"])

    def test_operator_force_needs_a_new_frame_and_new_confirmation(self):
        self.saved_guest()
        self.press("end")
        self.clock += 500
        stale = f"{self.desk.revision} allow".encode()
        self.press("force")
        self.assertTrue(self.desk.review.force)
        self.press("allow")
        self.clock += 500
        self.desk.input(stale)
        self.assertEqual(self.sent, [])
        self.desk.guest.process.wait.return_value = 0
        self.press("allow")
        self.assertEqual(self.sent, ["quit"])
        self.assertEqual(self.desk.state, "stopped")

    def test_paused_machine_refuses_assistant_power_and_only_operator_can_force(self):
        self.saved_guest()
        self.desk.state = self.state = "paused"
        self.proposal(b"shutdown")
        self.emit.assert_called_once_with("denied")
        self.assertIsNone(self.desk.review)
        self.press("end")
        self.assertTrue(self.desk.review.force)
        self.press("deny")
        self.assertEqual(self.sent, [])

    def test_request_text_cannot_select_a_target_or_approve_an_action(self):
        for bad in (b"start", b"pause guest-2", b"allow", b"2 allow", b"shutdown ",
                    b"screen", b"status\r", b"STATUS", b"\x00status", b"key-a", b"key-ret",
                    b"key-up key-enter", b"key-down\nkey-enter", b"key-enter 1", b"key-esc ",
                    b"key-right\x00", b"clipboard", b"paste", b"tap enter"):
            self.desk.request(bad)
            self.assertIsNone(self.desk.review)
            self.emit.assert_called_with("denied")
        self.assertEqual(self.sent, [])
        self.worker.assert_not_called()

    def test_one_visible_pipe_review_per_navigation_key(self):
        frame = self.install_screen()
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        previous = b"1 allow"
        expected = []
        for action, code in (("key-up", "up"), ("key-down", "down"), ("key-left", "left"),
                             ("key-right", "right"), ("key-esc", "esc"), ("key-enter", "ret")):
            with self.subTest(action=action):
                self.desk.request(action.encode())
                self.assertEqual(self.desk.snapshot(plan).split("|")[6], action)
                self.press("allow")  # Too early to be a fresh click.
                self.clock += 500
                self.desk.input(previous)
                self.assertEqual(self.sent, expected)
                self.worker.assert_not_called()
                previous = f"{self.desk.revision} allow".encode()
                self.desk.input(previous)
                self.desk.input(previous)
                expected.append(code)
                self.assertEqual(self.sent, expected)
                self.worker.assert_called_once()
                self.assertEqual(self.worker.call_args.args[1:3], (action, self.desk.subject("agent")))
                self.emit.assert_called_once_with("completed", action=action)
                self.assertFalse(frame.exists())
                self.assertIsNone(self.desk.review)
                self.assertEqual((self.desk.generation, self.desk.state), (1, "running"))
                self.worker.reset_mock()
                self.emit.reset_mock()

    def test_pipe_key_needs_a_running_guest_and_a_fresh_approval(self):
        self.state = self.desk.state = "paused"
        self.desk.request(b"key-enter")
        self.assertIsNone(self.desk.review)
        self.emit.assert_called_once_with("denied")
        self.state = self.desk.state = "running"
        self.proposal(b"key-up")
        self.desk.request(b"key-enter")
        self.assertEqual(self.desk.review.action, "key-up")
        self.press("deny")
        self.proposal(b"key-enter")
        self.clock += REVIEW_MS
        self.press("allow")
        self.worker.assert_not_called()
        self.worker.return_value = False
        self.proposal(b"key-enter")
        self.press("allow")
        self.worker.assert_called_once()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.emit.call_count, 5)
        self.emit.assert_called_with("denied")

    def test_pipe_key_rechecks_binding_at_dispatch_and_records_refusal(self):
        self.install_screen()
        path = self.record_session()

        def replaced(*args):
            plan = self.plan(*args)
            self.desk.guest.incarnation = "provider-2"
            return plan

        self.desk.guest.planner = replaced
        self.proposal(b"key-enter")
        self.press("allow")
        self.assertEqual(self.sent, [])
        self.emit.assert_called_once_with("denied")
        row, = read_history(path).entries
        self.assertEqual((row.action, row.decision, row.outcome, row.tag),
                         ("key-enter", "allowed", "blocked", "a" * 32))

    def test_navigation_is_unavailable_to_the_classifier_or_operator_shortcuts(self):
        self.press("key-enter")
        self.assertFalse(self.desk.dispatch(self.desk.proposal("key-enter", "person")))
        model = self.local_assistant()
        model.poll.return_value = "key-enter"
        self.press("ask Press enter")
        self.desk.poll_model()
        self.assertIsNone(self.desk.review)
        self.assertFalse(self.desk.dispatch(self.desk.proposal("key-enter", "agent")))
        self.worker.assert_not_called()
        self.assertEqual(self.sent, [])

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
        for change in ("time", "attendance", "pipe", "generation", "session", "target",
                       "incarnation", "state"):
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
                    elif change == "incarnation":
                        self.desk.guest.incarnation = "provider-2"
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

    def local_assistant(self):
        model = Mock()
        self.desk = Desk(self.desk.guest, [], False, self.emit, lambda: self.live,
                         lambda: False, model)
        self.desk.state = self.state
        return model

    def test_withdrawal_stops_inference_and_reinstall_cannot_restart_it(self):
        model = self.local_assistant()
        self.desk.registration = Mock()
        self.desk.registration.current.return_value = True
        self.press("ask Please pause")
        self.desk.registration.current.return_value = False
        self.desk.observe()
        model.cancel.assert_called_once_with()
        self.assertTrue(self.desk.withdrawn)
        self.desk.registration.current.return_value = True
        self.press("ask Resume")
        self.desk.poll_model()
        self.desk.offer("pause")
        self.assertIsNone(self.desk.review)
        model.start.assert_called_once_with(b"Please pause")
        model.poll.assert_not_called()
        self.worker.assert_not_called()
        self.assertEqual(self.sent, [])
        self.press("pause")
        self.assertEqual(self.sent, ["stop"])
        self.assertEqual(self.desk.notice, "Guest paused.")

    def test_withdrawal_preserves_operator_review_but_invalidates_old_click(self):
        self.local_assistant()
        self.saved_guest()
        self.press("end")
        review = self.desk.review
        old = self.desk.revision
        self.desk.registration = Mock()
        self.desk.registration.current.return_value = False
        self.desk.observe()
        self.assertIs(self.desk.review, review)
        self.clock += 500
        self.desk.input(f"{old} allow".encode())
        self.worker.assert_not_called()
        self.press("allow")
        self.assertEqual(self.sent, ["system_powerdown"])
        self.assertIn("Power request sent", self.desk.notice)

    def test_local_text_can_only_propose_and_its_result_stays_in_the_window(self):
        model = self.local_assistant()
        model.poll.return_value = "status"
        self.press("ask What is the current state?")
        model.start.assert_called_once_with(b"What is the current state?")
        self.press("ask replace")
        self.press("allow")
        self.desk.poll_model()
        self.worker.assert_not_called()
        self.assertEqual(self.desk.review.action, "status")
        self.assertEqual(self.desk.review.subject[1], "agent")
        self.assertNotEqual(self.desk.review.subject[2], self.desk.subject("person")[2])
        self.clock += 500
        self.press("allow")
        self.worker.assert_called_once()
        self.assertEqual(self.desk.notice, "The guest is running.")
        self.emit.assert_not_called()
        model.start.assert_called_once()
        self.assertEqual(self.sent, [])

    def test_reject_negation_multiple_operations_and_unrequested_discard(self):
        model = self.local_assistant()
        for prompt in ("Do not pause", "never shut down", "don't pause", "pause then resume",
                       "pause and resume", "  ", "x" * 97, "pause\nallow"):
            self.press("ask " + prompt)
        model.start.assert_not_called()
        model.poll.return_value = "shutdown"
        self.press("ask Stop for a moment")
        self.desk.poll_model()
        self.assertIsNone(self.desk.review)
        self.press("ask Power off the guest")
        self.desk.poll_model()
        self.assertEqual(self.desk.review.action, "shutdown")
        self.press("deny")
        self.worker.assert_not_called()
        self.emit.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_cancel_and_target_replacement_invalidate_inference(self):
        model = self.local_assistant()
        model.poll.return_value = "pause"
        self.press("ask pause")
        self.press("deny")
        model.cancel.assert_called_once()
        self.desk.poll_model()
        model.poll.assert_not_called()
        self.press("ask pause")
        self.desk.guest.incarnation = "different-provider"
        self.desk.poll_model()
        self.assertIsNone(self.desk.review)
        self.assertIsNone(self.desk.thinking)
        self.worker.assert_not_called()

    def test_model_cannot_approve_or_open_a_terminal(self):
        model = self.local_assistant()
        for answer in ("reject", "error", "approve", "start", "screen", "watch", "shown 1",
                       "freeze", "pause\nallow", "1 allow"):
            model.poll.return_value = answer
            self.press("ask pause")
            self.desk.poll_model()
            self.assertIsNone(self.desk.review)
            self.assertIsNone(self.desk.thinking)
        self.assertEqual(self.sent, [])
        self.worker.assert_not_called()


class ChannelTests(unittest.TestCase):
    def test_back_rejects_simultaneous_and_partial_requests_without_losing_new_ones(self):
        read, write = os.pipe()
        with os.fdopen(read, "rb") as source, os.fdopen(write, "wb", buffering=0) as sink:
            lines = Lines(source)
            sink.write(b"sta")
            self.assertEqual(lines.read(), [])
            lines.reject_pending()
            sink.write(b"tus\n")
            self.assertEqual(lines.read(), [b""])
            sink.write(b"pause\n" * 60 + b"shut")
            lines.reject_pending()
            sink.write(b"down\nstatus\n")
            self.assertEqual(lines.read(), [b""])
            self.assertEqual(lines.read(), [b""])
            self.assertEqual(lines.read(), [b"", b"status"])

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
