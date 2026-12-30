# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Only a completed local installer session can return a disk for setup."""

from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from desk import Desk, run_desk
from media import Media
from monitor import MonitorClosed, MonitorError
from provider import Refused


class InstallerExitTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(requests=False, assistant=None, window=True, record=None)
        self.disk = Media(7, "qcow2", 1024**3, True)
        self.iso = Media(8, "iso", 4096)
        self.plan = dict(profile="lambda", memory_mib=512, cpus=1, accelerator="tcg", firmware="bios")
        self.guest = Mock(persistent=True, stream_status=None, _variables=None)
        self.guest.act.return_value = "stopped"
        self.refresh = Mock()

    def finish(self, *, action=None, status=0, attended=True, **options):
        # Keep the real frame handshake, control loop, supervision and teardown.
        reader, writer = os.pipe()
        display = Mock(stdout=os.fdopen(reader, "rb"))
        display.poll.return_value = None if attended else 0
        self.guest.process.poll.return_value = status

        def start(desk):
            desk.state = "running"
            if action == "pending":
                desk.review = desk.proposal("shutdown", "person")
            elif action == "status":
                desk.observe()
            elif action == "capture":
                desk.show_screen()
            elif action in ("power", "force"):
                decision = desk.proposal("shutdown", "person", force=action == "force")
                self.assertTrue(desk.dispatch(decision))

        with display.stdout, os.fdopen(writer, "wb", buffering=0) as ui, tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, DISPLAY=":test"), patch("desk.subprocess.Popen", return_value=display), \
             patch("desk.launch", return_value=nullcontext(self.guest)), patch.object(Desk, "start", start), \
             patch("desk.authorize", return_value=True), patch("desk.after_install", self.refresh):
            ui.write(b"ready\n")
            return run_desk((["display"], []), Path(tmp), self.args, "qemu", self.disk, self.plan,
                            Mock(), Mock(), cdrom=self.iso, **options)

    def test_clean_exit_returns_the_held_disk_and_firmware_for_review(self):
        self.assertIs(self.finish(review_install=True), self.refresh.return_value)
        self.refresh.assert_called_once_with(self.disk, None)
        self.plan["firmware"] = "uefi"
        self.guest._variables = object()
        self.assertIs(self.finish(review_install=True), self.refresh.return_value)
        self.refresh.assert_called_with(self.disk, self.guest._variables)

    def test_pending_review_power_request_force_and_lost_display_do_not_reopen_setup(self):
        for case in (dict(action="pending"), dict(action="power"), dict(action="force"), dict(attended=False)):
            with self.subTest(case=case):
                self.assertIsNone(self.finish(review_install=True, **case))
        self.guest.powerdown.assert_called_once()
        self.guest.act.assert_called_once()
        self.refresh.assert_not_called()

    def test_disconnect_during_observation_requires_confirmed_exit_without_retry(self):
        for action in ("status", "capture"):
            with self.subTest(action=action):
                self.guest.reset_mock()
                self.guest.state.side_effect = self.guest.act.side_effect = MonitorClosed("closed")
                self.guest.process.wait.return_value = 0
                self.assertIs(self.finish(action=action, status=None, review_install=True), self.refresh.return_value)
                self.guest.process.wait.assert_called_once_with(timeout=2)
                self.assertEqual(self.guest.act.call_count + self.guest.state.call_count, 1)

    def test_failed_or_still_running_child_and_lost_actions_are_never_clean_exits(self):
        self.guest.state.side_effect = MonitorClosed("closed")
        self.guest.process.wait.return_value = 1
        with self.assertRaisesRegex(MonitorError, "process failed"):
            self.finish(action="status", status=None, review_install=True)
        self.guest.process.wait.side_effect = subprocess.TimeoutExpired("qemu", 2)
        with self.assertRaisesRegex(MonitorError, "still running"):
            self.finish(action="status", status=None, review_install=True)
        self.guest.process.wait.reset_mock()
        self.guest.powerdown.side_effect = MonitorClosed("lost power reply")
        with self.assertRaisesRegex(MonitorClosed, "lost power reply"):
            self.finish(action="power", status=None, review_install=True)
        self.guest.process.wait.assert_not_called()
        self.refresh.assert_not_called()

    def test_direct_catalogue_assisted_and_disk_only_launches_end_the_session(self):
        self.assertIsNone(self.finish())
        self.assertIsNone(self.finish(review_install=True, registration=Mock()))
        self.args.assistant = Path("unused")
        with patch("local_model.LocalModel"):
            self.assertIsNone(self.finish(review_install=True))
        self.args.assistant = None
        self.iso = None
        self.assertIsNone(self.finish(review_install=True))
        self.refresh.assert_not_called()

    def test_request_pipe_and_history_remain_single_session(self):
        self.args.requests = True
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as source, os.fdopen(writer, "wb"), patch("sys.stdin", source), \
             tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(self.finish(review_install=True))
            self.args.record = Path(tmp) / "Reviews"
            self.assertIsNone(self.finish(review_install=True))
            self.assertTrue(self.args.record.is_file())
        self.refresh.assert_not_called()

    def test_failure_and_firmware_mismatch_reach_the_caller(self):
        with self.assertRaisesRegex(MonitorError, "process failed"):
            self.finish(review_install=True, status=1)
        for mode, store in (("bios", object()), ("uefi", None)):
            self.plan["firmware"] = mode
            self.guest._variables = store
            with self.assertRaisesRegex(Refused, "firmware"):
                self.finish(review_install=True)
        self.refresh.assert_not_called()
