# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from chooser import (choose_archive, choose_copy, choose_image, choose_installer, choose_machine,
                     confirm_shared_archive, show_error)


class ChooserTests(unittest.TestCase):
    def setUp(self):
        display = patch.dict(os.environ, {"DISPLAY": ":private"}, clear=True)
        display.start()
        self.addCleanup(display.stop)
        lookup = patch("chooser.shutil.which", return_value="/usr/bin/zenity")
        self.which = lookup.start()
        self.addCleanup(lookup.stop)
        launch = patch("chooser.subprocess.run")
        self.run = launch.start()
        self.addCleanup(launch.stop)

    def reply(self, status=0, output=b"", errors=b""):
        self.run.return_value = subprocess.CompletedProcess([], status, output, errors)

    def test_exact_filename_filters_and_setup_intent(self):
        path = "/tmp/Δ disk  $HOME | --save.img  "
        self.reply(output=os.fsencode(path) + b"\n")
        self.assertEqual(choose_image(), path)
        args, = self.run.call_args.args
        self.assertEqual(args[:2], ["/usr/bin/zenity", "--file-selection"])
        self.assertNotIn("--multiple", args)
        self.assertNotIn(path, args)
        self.assertIn("setup", " ".join(args))
        for suffix in ("img", "iso", "raw", "qcow2", "fission-archive", "FISSION-ARCHIVE"):
            self.assertIn("*." + suffix, " ".join(args))
        self.assertIn("--file-filter=All Files | *", args)
        self.assertIs(self.run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertFalse(self.run.call_args.kwargs.get("shell"))

    def test_archive_defaults_keep_exports_outside_bundles_and_recover_to_home(self):
        for source in ("Lab.fission/machine.fission", "Lab.fission-snapshot/snapshot.fission", "Lab.fission"):
            self.reply(output=b"/media/Portable disk/Lab\n")
            self.assertEqual(choose_archive(Path("/tmp") / source), "/media/Portable disk/Lab.fission-archive")
            self.assertIn("--filename=/tmp/Lab.fission-archive", self.run.call_args.args[0])
        path = "/media/Portable disk/Lab.FISSION-ARCHIVE"
        self.reply(output=os.fsencode(path) + b"\n")
        self.assertEqual(choose_archive("/tmp/Lab.fission"), path)
        self.reply(1)
        self.assertIsNone(choose_archive("/tmp/Lab.fission"))
        with patch("chooser.Path.home", return_value=Path("/home/operator")):
            self.assertIsNone(choose_copy(path, restoring=True))
        self.assertIn("--filename=/home/operator/Lab recovered.fission", self.run.call_args.args[0])

    def test_only_clean_confirmation_allows_one_shared_export(self):
        path = "/media/Portable disk/<Lab> & tools.fission-archive"
        for status, data, accepted in ((1, b"", False), (0, b"yes\n", False), (0, b"", True), (1, b"", False)):
            self.reply(status, data)
            self.assertIs(confirm_shared_archive(path), accepted)
            args = self.run.call_args.args[0]
            for option in ("--question", "--no-markup", "--default-cancel"):
                self.assertIn(option, args)
            message = next(arg for arg in args if arg.startswith("--text="))
            self.assertIn(path, message)
            self.assertIn("unencrypted", message)
            self.assertIn("saved UEFI settings", message)
        self.assertEqual(self.run.call_count, 4)

    def test_saved_machine_and_installation_pickers(self):
        self.reply(0, b"/tmp/Copy one\n")
        self.assertEqual(choose_machine(), "/tmp/Copy one.fission")
        self.assertIn("--save", self.run.call_args.args[0])
        self.reply(0, b"/tmp/Copy two.fission\n")
        self.assertEqual(choose_machine(), "/tmp/Copy two.fission")
        self.reply(1)
        self.assertIsNone(choose_machine())
        self.reply(0, b"/tmp/Install.iso\n")
        self.assertEqual(choose_installer(), "/tmp/Install.iso")
        self.assertNotIn("--save", self.run.call_args.args[0])
        self.reply(0, b"/tmp/Copy one.fission/machine.fission\n")
        self.assertEqual(choose_image(), "/tmp/Copy one.fission/machine.fission")
        self.assertIn("machine.fission", " ".join(self.run.call_args.args[0]))

    def test_snapshot_and_restore_default_to_siblings_of_the_opened_bundle(self):
        source = Path("/tmp/Guest.fission/machine.fission")
        backup = Path("/tmp/Guest backup.fission-snapshot")
        self.reply(output=b"/tmp/Before upgrade\n")
        self.assertEqual(choose_copy(source, restoring=False), "/tmp/Before upgrade.fission-snapshot")
        self.assertIn("--filename=" + str(backup), self.run.call_args.args[0])
        self.reply(output=b"/tmp/Recovered.fission\n")
        self.assertEqual(choose_copy(backup / "snapshot.fission", restoring=True), "/tmp/Recovered.fission")
        self.assertIn("--filename=/tmp/Guest backup recovered.fission", self.run.call_args.args[0])
        self.reply(1)
        self.assertIsNone(choose_copy(backup, restoring=True))
        self.assertIsNone(choose_copy(source, restoring=False))
        self.assertIsNone(choose_image())
        self.assertIn("snapshot.fission", " ".join(self.run.call_args.args[0]))

    def test_cancel_even_with_harmless_gtk_warnings(self):
        self.reply(1, errors=b"Gtk-Message: GtkDialog mapped without a transient parent.\n")
        self.assertIsNone(choose_image())

    def test_invalid_or_multiple_paths(self):
        for output in (b"", b"\n", b"relative.iso\n", b"file:///tmp/guest.iso\n", b"//host/file",
                       b"/a\n/b\n", b"/a\n\n", b"/a\rb", b"/a\0b", b"/tmp/"):
            with self.subTest(output=output), self.assertRaises(RuntimeError):
                self.reply(output=output)
                choose_image()

    def test_no_display_or_tool(self):
        del os.environ["DISPLAY"]
        with self.assertRaisesRegex(RuntimeError, "display"):
            choose_image()
        os.environ["WAYLAND_DISPLAY"] = "wayland-private"
        self.which.return_value = None
        with self.assertRaisesRegex(RuntimeError, "Zenity"):
            choose_image()
        self.run.assert_not_called()

    def test_unreachable_display_backend_or_spawn_error(self):
        self.reply(1, errors=b"Gtk-WARNING **: Failed to open display\n")
        with self.assertRaisesRegex(RuntimeError, "display"):
            choose_image()
        for status in (2, 255, -9):
            self.reply(status, errors=b"internal detail")
            with self.assertRaises(RuntimeError) as error:
                choose_image()
            self.assertNotIn("internal detail", str(error.exception))
        self.run.side_effect = OSError("internal detail")
        with self.assertRaises(RuntimeError):
            show_error("Oops")

    def test_error_text_is_literal_and_one_argument(self):
        self.reply()
        message = '--file-selection <b>text</b> & "$(false)"'
        show_error(message)
        args, = self.run.call_args.args
        self.assertIn("--error", args)
        self.assertIn("--no-markup", args)
        self.assertIn("--text=" + message, args)
        self.assertNotIn("--file-selection", args)
        self.assertFalse(self.run.call_args.kwargs.get("shell"))
