# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Keep operator setup independent of the guest, requests and build environment."""

from argparse import Namespace
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader("launcher", str(ROOT / "fission"))
host = importlib.util.module_from_spec(importlib.util.spec_from_loader("launcher", loader))
loader.exec_module(host)

from provider import Refused
from startup import Choice, desktop_commands, image_label, parse_setup, review_machine


class SettingsTests(unittest.TestCase):
    def test_exact_single_response(self):
        self.assertEqual(parse_setup(b"start 64 1 tcg 0 1 temporary 8\n"),
                         Choice("start", "64", "1", "tcg", False, True))
        self.assertEqual(parse_setup(b"start 4096 4 kvm 1 0 create 32\n"),
                         Choice("start", "4096", "4", "kvm", True, False, "create", "32"))
        self.assertIsNone(parse_setup(b"cancel\n"))
        self.assertEqual(parse_setup(b"choose 256 1 tcg 1 0 saved 8\n").action, "choose")
        good = b"start 256 1 tcg 0 0 temporary 8\n"
        for reply in (b"", b"allow\n", b"pause\n", good + good, good.replace(b"temporary", b"other"),
                      good.replace(b"8", b"64"), good.rstrip(), good + b"other.img\n",
                      good.replace(b"256", b"8192"), good.replace(b"1 ", b"5 "), good.replace(b"tcg", b"auto"),
                      good.replace(b"0 0", b"1 2"), b"start 256 1 tcg 0 0\x00\n"):
            with self.subTest(reply=reply), self.assertRaises(Refused):
                parse_setup(reply)

    def test_label_does_not_leak_directories_or_extend_the_record(self):
        name = image_label("/hidden/location/" + "x" * 90 + "\u202e|\n.iso")
        self.assertLessEqual(len(name), 42)
        self.assertTrue(name.endswith(".iso") and name.isascii())
        for char in ("/", "|", "\n", "\r"):
            self.assertNotIn(char, name)

    def test_failed_display_cannot_return_a_start(self):
        plan = dict(profile="iso", memory_mib=512, cpus=1, accelerator="tcg")
        with tempfile.TemporaryDirectory() as base, patch("startup.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, b"start 512 1 tcg 1 0 saved 8\n")
            with self.assertRaises(Refused):
                review_machine(["desk"], Path(base), "disk.iso", Namespace(size=1024), plan, False, False)
            self.assertEqual(list(Path(base).iterdir()), [])
            self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_display_cannot_switch_a_source_into_a_writable_machine(self):
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        with tempfile.TemporaryDirectory() as base, patch("startup.subprocess.run") as run:
            for saved, answer in ((False, b"start 256 1 tcg 1 0 saved 8\n"),
                                  (True, b"start 256 1 tcg 1 0 temporary 8\n"),
                                  (False, b"cdrom 256 1 tcg 1 0 temporary 8\n")):
                run.return_value = subprocess.CompletedProcess([], 0, answer)
                media = Namespace(size=1024, persistent=saved, kind="raw")
                with self.assertRaisesRegex(Refused, "does not match"):
                    review_machine(["desk"], Path(base), "file", media, plan, False, False)

    def test_missing_prebuilt_worker_cannot_select_development_tools(self):
        with tempfile.TemporaryDirectory() as base, patch("startup.build_admission") as build:
            runtime = Path(base)
            (runtime / "desk.native").symlink_to(sys.executable)
            with self.assertRaisesRegex(Refused, "approval.native"):
                desktop_commands(ROOT, None, runtime, runtime)
            build.assert_not_called()


class SelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.disk = self.base / "boot disk.img"
        self.disk.write_bytes(bytes(510) + b"\x55\xaa")
        self.args = Namespace(image=str(self.disk), assistant=None, requests=False)
        self.planner = Mock(return_value=dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg"))
        for target, value in (("launcher.session_planner", self.planner), ("launcher.has_kvm", False),
                              ("startup.desktop_commands", (["desk"], ["worker"])),
                              ("desk.run_desk", None), ("chooser.choose_image", None)):
            module, name = target.split(".")
            if module == "launcher":
                context = patch.object(host, name, return_value=value)
            else:
                context = patch(target, return_value=value)
            setattr(self, name, context.start())
            self.addCleanup(context.stop)
        display = patch.dict(os.environ, DISPLAY=":private")
        display.start()
        self.addCleanup(display.stop)

    def launch(self):
        host.open_graphical(self.args, None, self.base, "qemu", Mock())

    def test_file_replacement_cannot_retarget_the_reviewed_guest(self):
        inode = self.disk.stat().st_ino

        def replace(*args):
            self.disk.rename(self.base / "original.img")
            self.disk.write_bytes(b"other image")
            return Choice("start", "512", "2", "tcg", False, True)

        def confirm(commands, scratch, args, executable, media, *rest):
            self.assertEqual(os.fstat(media.fd).st_ino, inode)
            self.assertFalse(args.window)

        self.run_desk.side_effect = confirm
        with patch("startup.review_machine", side_effect=replace):
            self.launch()
        self.run_desk.assert_called_once()
        self.planner.assert_called_with("plan", "raw", "512", "2", "tcg", "unavailable")

    def test_picker_dismissal_preserves_the_reviewed_image_and_settings(self):
        choice = Choice("choose", "512", "2", "tcg", False, True)
        with patch("startup.review_machine", side_effect=[choice, None]) as review:
            self.launch()
        self.choose_image.assert_called_once()
        first, second = review.call_args_list
        self.assertIs(first.args[3], second.args[3])
        self.assertEqual(second.args[-1], choice)
        self.run_desk.assert_not_called()

    def test_replacement_gets_fresh_defaults_and_a_separate_start_decision(self):
        replacement = self.base / "replacement.img"
        replacement.write_bytes(self.disk.read_bytes())
        self.choose_image.return_value = str(replacement)
        choice = Choice("choose", "512", "2", "tcg", False, True)
        with patch("startup.review_machine", side_effect=[choice, None]) as review:
            self.launch()
        first, second = review.call_args_list
        self.assertIsNot(first.args[3], second.args[3])
        self.assertEqual(second.args[2], str(replacement))
        self.assertIsNone(second.args[-1])
        self.run_desk.assert_not_called()

    def test_picker_cancel_skips_compilation_and_guest(self):
        self.args.image = None
        self.launch()
        self.session_planner.assert_not_called()
        self.desktop_commands.assert_not_called()
        self.run_desk.assert_not_called()

    def test_cancel_save_returns_to_original_setup_without_creating_a_machine(self):
        create = Choice("start", "512", "2", "tcg", False, True, "create")
        with patch("chooser.choose_machine", return_value=None), \
                patch("startup.review_machine", side_effect=[create, None]) as review:
            self.launch()
        first, second = review.call_args_list
        self.assertIs(first.args[3], second.args[3])
        self.assertEqual(second.args[-1], create)
        self.run_desk.assert_not_called()
        self.assertEqual(list(self.base.iterdir()), [self.disk])

    def test_new_machine_has_its_own_descriptor_before_guest_dispatch(self):
        dest = self.base / "Copy.fission"
        create = Choice("start", "512", "2", "tcg", False, True, "create")
        self.planner.side_effect = [self.planner.return_value, self.planner.return_value, {"capacity": 512}]

        def inspect(commands, scratch, args, executable, disk, *rest):
            self.assertTrue(disk.persistent)
            self.assertNotEqual(os.fstat(disk.fd).st_ino, self.disk.stat().st_ino)
            self.assertEqual(os.fstat(disk.fd).st_ino, (dest / "disk.img").stat().st_ino)
            self.assertIsNone(rest[-1])

        self.run_desk.side_effect = inspect
        with patch("chooser.choose_machine", return_value=dest), patch("startup.review_machine", return_value=create):
            self.launch()
        self.planner.assert_called_with("storage", "raw", "512", "auto")
        self.run_desk.assert_called_once()
        self.assertEqual(self.disk.read_bytes(), (dest / "disk.img").read_bytes())

    def test_recheck_acceleration_at_start(self):
        self.has_kvm.side_effect = [True, False]
        self.planner.side_effect = [self.planner.return_value, Refused("KVM unavailable")]
        with patch("startup.review_machine", return_value=Choice("start", "256", "1", "kvm", True, False)):
            with self.assertRaisesRegex(Refused, "KVM unavailable"):
                self.launch()
        self.planner.assert_called_with("plan", "raw", "256", "1", "kvm", "unavailable")
        self.run_desk.assert_not_called()
