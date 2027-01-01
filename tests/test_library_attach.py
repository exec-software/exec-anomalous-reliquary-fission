# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise disc selection while a saved machine stays locked in setup."""

from argparse import Namespace
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_startup import host
from test_media import bios_disk, change_payload, hybrid_disc
from library import Library, open_library
from machine import create_machine, open_machine
from media import check_source, open_media


ATTACH = b"cdrom 512 2 tcg 0 0 saved 8 bios\n"
DISC = b"review 1 attach 1 0|repair\n"
START = b"start 512 2 tcg 0 0 saved 8 bios\n"
CANCEL = b"cancel\n"


class LibraryAttachTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)
        self.folder = self.base / "Library"
        self.folder.mkdir()
        self.machine = self.folder / "Lab.fission"
        source = self.base / "boot.img"
        source.write_bytes(bios_disk())
        with open_media(source) as disk, create_machine(self.machine, disk, disk.size):
            pass
        self.disc = self.folder / "Repair.iso"
        self.disc.write_bytes(hybrid_disc())
        (self.folder / "Another.iso").write_bytes(hybrid_disc(efi=True))
        self.desk = Mock(return_value=None)
        self.error = Mock()
        self.choose = Mock(side_effect=AssertionError("Unexpected external installer dialog"))
        self.setups = []
        self.headers = []

    def review(self, *replies, registration=None):
        answers = iter((b"review 1 machine 1 0|lab\n", ATTACH, *replies))

        def display(command, scratch, fields, mode="setup"):
            if mode == "library":
                header, *rows = fields[0].splitlines()
                self.headers.append(header.split("|")[2:])
                if self.headers[-1][0] == "attach":
                    self.assertEqual([row.split("|")[0] for row in rows], ["iso", "iso"])
                    with self.assertRaisesRegex(ValueError, "in use"), open_machine(self.machine):
                        self.fail("The installer picker released the machine")
            else:
                self.assertEqual(fields[4], self.machine.name)
                self.setups.append(fields)
            answer = next(answers)
            return answer() if callable(answer) else answer

        def plan(action, *args):
            if action == "firmware":
                return {"firmware": args[1]}
            return dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")

        args = Namespace(directory=self.folder, assistant=None, requests=False)
        with open_library(self.folder) as library, patch("startup._display", side_effect=display), \
                patch.object(host, "session_planner", return_value=plan), patch("desk.run_desk", self.desk), \
                patch("chooser.show_error", self.error), patch("chooser.choose_installer", self.choose):
            host._review_media(args, None, self.base, "qemu", Mock(), ([], []), registration, library)
        self.assertIsNone(next(answers, None))

    def test_cancel_keeps_the_machine_edits_and_original_library_search(self):
        self.review(b"refresh attach 1 0|pair\n", CANCEL, CANCEL, CANCEL)
        self.assertEqual(self.headers[-2:], [["attach", "1", "0", "pair"], ["machine", "1", "0", "lab"]])
        self.assertEqual(self.setups[-1][1:3], ("512", "2"))
        self.assertEqual(self.setups[-1][12], "-")
        self.error.assert_not_called()
        self.desk.assert_not_called()

    def test_full_folder_during_refresh_keeps_the_machine_open_for_retry(self):
        # The library may grow after the machine was selected.
        extra = [self.folder / f"New {i}.iso" for i in range(254)]

        def fill():
            for path in extra:
                path.touch()
            return b"refresh attach 1 0\n"

        def retry():
            self.assertIn("256", self.error.call_args.args[0])
            self.assertEqual(self.setups[-1][1:3], ("512", "2"))
            self.assertEqual(self.setups[-1][12], "-")
            with self.assertRaisesRegex(ValueError, "in use"), open_machine(self.machine):
                self.fail("A failed refresh released the machine")
            for path in extra:
                path.unlink()
            return ATTACH

        self.review(fill, retry, DISC, CANCEL, CANCEL)
        self.error.assert_called_once()
        self.assertEqual(self.setups[-1][12], self.disc.name)
        self.desk.assert_not_called()

    def test_cancel_external_picker_then_attach_an_outside_disc(self):
        other = self.base / "External.iso"
        other.write_bytes(hybrid_disc(efi=True))
        self.choose.side_effect = [None, str(other)]
        choose = b"choose attach 1 0|repair\n"
        self.review(choose, choose, CANCEL, CANCEL)
        self.assertEqual(self.headers[2], ["attach", "1", "0", "repair"])
        self.assertEqual(self.setups[-1][12], other.name)
        self.assertEqual(self.setups[-1][17:19], ("uefi", "uefi"))
        self.error.assert_not_called()
        self.desk.assert_not_called()

    def test_start_uses_the_reviewed_descriptor_after_a_rename(self):
        original = self.disc.stat()

        def start():
            self.assertEqual(self.setups[-1][12], self.disc.name)
            self.disc.rename(self.base / "Moved.iso")
            self.disc.write_bytes(hybrid_disc(efi=True))
            return START

        def run(*args, **kwargs):
            self.assertTrue(os.path.samestat(check_source(args[-2]), original))
            self.assertTrue(kwargs["review_install"])

        self.desk.side_effect = run
        self.review(DISC, start)
        self.desk.assert_called_once()
        self.assertTrue(self.desk.call_args.args[-2].owner.closed)
        self.error.assert_not_called()

    def test_modified_installer_returns_to_setup_without_booting_the_disk(self):
        def edit():
            change_payload(self.disc)
            return START

        self.review(DISC, edit, CANCEL, CANCEL)
        self.assertEqual([s[12] for s in self.setups], ["-", self.disc.name, "-"])
        self.assertEqual(self.error.call_args.kwargs["title"], "Installer changed")
        self.desk.assert_not_called()

    def test_replacement_before_attachment_requires_a_new_selection(self):
        def replace():
            copy = self.base / "Copy.iso"
            copy.write_bytes(self.disc.read_bytes())
            copy.replace(self.disc)
            return DISC

        self.review(replace, CANCEL, CANCEL)
        self.assertEqual([s[12] for s in self.setups], ["-", "-"])
        self.assertEqual(self.error.call_args.kwargs["title"], "Cannot attach ISO")
        self.desk.assert_not_called()

    def test_withdrawal_in_the_disc_list_stops_before_opening_the_selected_row(self):
        registration = Mock()

        def withdraw():
            registration.recheck.side_effect = ValueError("withdrawn")
            return DISC

        with patch.object(Library, "open", autospec=True, side_effect=Library.open) as opened, \
                self.assertRaisesRegex(RuntimeError, "withdrawn"):
            self.review(withdraw, registration=registration)
        self.assertEqual([call.args[1].category for call in opened.call_args_list], ["machine"])
        self.desk.assert_not_called()
        self.error.assert_not_called()
        with open_machine(self.machine):
            pass
