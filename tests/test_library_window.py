# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise the host boundary between a library row and the pre-boot review."""

from argparse import Namespace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_startup import host
from test_media import hybrid_disc
from chooser import choose_library, choose_machine
from library import Row, open_library
from machine import create_machine, open_machine
from media import open_media
from provider import Refused
from startup import LibraryView, review_library
from test_saved_session import LAUNCHER


class LibraryWindowTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name)
        self.folder = self.base / "Private folder"
        self.folder.mkdir()
        self.machine = self.folder / "Local.fission"
        self.disk = self.base / "disk.img"
        self.disk.write_bytes(bytes(510) + b"\x55\xaa")
        with open_media(self.disk) as media, create_machine(self.machine, media, media.size):
            pass
        self.ready = Row("Guest.fission", "machine", "raw", 512, "ready")
        self.busy = Row("Held.fission", "machine", "", 0, "busy")
        self.copy = Row("Copy.fission-snapshot", "snapshot", "raw", 512, "ready")

    def review(self, rows, reply, view=LibraryView()):
        with patch("startup._display", return_value=reply) as display:
            result = review_library([], self.base, self.folder, rows, 2 * 1024**4, view)
        record, = display.call_args.args[2]
        return result, record.splitlines()

    def test_reply_is_a_slot_on_a_filtered_page(self):
        rows = [self.busy, self.copy] + [Row(f"{n}.fission", "machine", "raw", 512, "ready") for n in range(8)]
        result, _ = self.review(rows, b"review 2 machine 2 1\n")
        view, action, item = result
        self.assertEqual(view, LibraryView("machine", 2, True))
        self.assertEqual(action, "review")
        self.assertIs(item, rows[8])
        result, record = self.review([self.ready], b"cancel\n", view)
        self.assertIsNone(result)
        self.assertEqual(record[0], "Private folder|2.0 TiB|machine|1|1")

    def test_attachment_view_cannot_switch_to_or_from_a_general_inventory(self):
        disc = Row("Repair.iso", "iso", "iso", 40960, "ready", ("uefi",))
        view = LibraryView("attach", dark=True, query="pair")
        result, lines = self.review([disc], b"review 1 attach 1 1|pair\n", view)
        self.assertEqual(result, (view, "review", disc))
        self.assertEqual(lines, ["Private folder|2.0 TiB|attach|1|1|pair", "iso|Repair|uefi|40.0 KiB|ready"])
        for reply in (b"review 1 all 1 0\n", b"review 1 iso 1 0\n", b"choose machine 1 0\n",
                      b"refresh iso 1 0\n", b"review 1 attach 1 1|other\n", b"start 1 attach 1 0\n"):
            with self.subTest(reply=reply), self.assertRaises(Refused):
                self.review([disc], reply, view)
        with self.assertRaises(Refused):
            self.review([disc], b"review 1 attach 1 1\n")
        with patch("startup._display") as display, self.assertRaises(Refused):
            review_library([], self.base, self.folder, [disc, self.ready], 0, view)
        display.assert_not_called()

    def test_search_resolves_the_returned_filter_and_clamps_a_shorter_result_on_refresh(self):
        guests = [Row(f"Test Run {i}.fission", "machine", "raw", 512, "ready") for i in range(7)]
        backup = Row("Test Run.fission-snapshot", "snapshot", "raw", 512, "ready")
        rows = [self.ready, backup, *guests]
        result, lines = self.review(rows, b"review 1 machine 2 1|sT r\n", LibraryView("all", 1, False, "guest"))
        self.assertEqual(lines[0], "Private folder|2.0 TiB|all|1|0|guest")
        self.assertEqual(len(lines), len(rows) + 1)
        self.assertEqual(result, (LibraryView("machine", 2, True, "sT r"), "review", guests[-1]))
        cleared, lines = self.review(rows[:-1], b"review 1 all 1 0\n", result[0])
        self.assertEqual(lines[0], "Private folder|2.0 TiB|machine|1|1|sT r")
        self.assertEqual(cleared, (LibraryView(), "review", self.ready))
        for reply in (b"review 2 machine 2 1|sT r\n", b"refresh machine 2 1|guest\n"):
            with self.subTest(reply=reply), self.assertRaises(Refused):
                self.review(rows, reply)

    def test_search_matches_only_displayed_names_and_keeps_unavailable_slots(self):
        hidden = Row("x" * 30 + "Secret" + "y" * 30 + ".fission", "machine", "raw", 512, "ready")
        invalid = Row("Held.iso", "iso", "", 0, "unavailable")
        last = Row("Held copy.fission", "machine", "raw", 512, "ready")
        rows = [self.ready, hidden, self.busy, invalid, last]
        self.assertIs(self.review(rows, b"review 3 all 1 0|held\n")[0][2], last)
        for target in (b"1 all 1 0|secret", b"1 all 1 0|fission", b"1 all 1 0| guest",
                       b"1 all 1 0|held", b"2 all 1 0|held"):
            with self.subTest(target=target), self.assertRaises(Refused):
                self.review(rows, b"review " + target + b"\n")

    def test_search_by_unique_suffix_still_confirms_the_original_filename(self):
        rows = [Row(name, "machine", "raw", 512, "ready") for name in ("Foo|A.fission", "Foo\nA.fission")]
        reply = b"review 1 all 1 0|?a [2]\n"
        with patch("startup.confirm_library_item", return_value=False) as confirm:
            result, _ = self.review(rows, reply)
            self.assertEqual(result, (LibraryView("all", 1, False, "?a [2]"), "refresh", None))
            confirm.assert_called_once_with("Foo?A [2]", rows[1].name)
            confirm.return_value = True
            self.assertIs(self.review(rows, reply)[0][2], rows[1])

    def test_search_reply_requires_one_bounded_printable_query(self):
        query = b" {" + b"x" * 28 + b"}~"
        result, _ = self.review([], b"refresh all 1 0|" + query + b"\n")
        self.assertEqual(result, (LibraryView("all", 1, False, query.decode("ascii")), "refresh", None))
        for invalid in (b"", query + b"x", b"a|b", b"a\nb", b"a\r", b"\t", b"\0", b"\x7f", b"\x80"):
            with self.subTest(query=invalid), self.assertRaises(Refused):
                self.review([], b"refresh all 1 0|" + invalid + b"\n")

    def test_iso_filter_uses_the_visible_slot_and_only_the_declared_boot_modes(self):
        invalid = Row("Bad.iso", "iso", "", 0, "unavailable")
        discs = [Row(f"Disc {i}.iso", "iso", "iso", 40960, "ready", ("bios", "uefi")) for i in range(6)]
        rows = [self.busy, invalid, *discs, self.ready]
        result, values = self.review(rows, b"review 1 iso 2 1\n")
        self.assertEqual(result, (LibraryView("iso", 2, True), "review", discs[-1]))
        self.assertEqual(values[2], "iso|Bad|-|-|unavailable")
        self.assertEqual(values[3], "iso|Disc 0|both|40.0 KiB|ready")
        for reply in (b"review 1 iso 1 0\n", b"review 2 iso 2 0\n", b"review 1 iso 3 0\n"):
            with self.assertRaises(Refused):
                self.review(rows, reply)

    def test_invalid_replies_cannot_select_a_path_or_a_busy_or_unseen_row(self):
        for reply in (b"review 1 all 1 0\n", b"review 3 all 1 0\n", b"review 1 archive 1 0\n",
                      b"review 1 all 2 0\n", b"review 0 all 1 0\n", b"review 01 all 1 0\n",
                      b"review 2 all 1 0\ncancel\n", b"start 2 all 1 0\n", b"choose ../guest 1 0\n",
                      b"refresh all 0 0\n", b"review 2 all 1 2\n", b"approve\n", b"cancel"):
            with self.subTest(reply=reply), self.assertRaises(Refused):
                self.review([self.busy, self.ready], reply)

    def test_panel_excludes_paths_delimiters_and_private_identifiers(self):
        name = "Private | name\n\u202e" + "x" * 80 + ".fission"
        row = Row(name, "machine", "qcow2", 1024 ** 3, "ready")
        result, lines = self.review([row], b"review 1 all 1 0\n")
        self.assertIs(result[2], row)
        self.assertEqual(len(lines), 2)
        category, label, kind, size, state = lines[1].split("|")
        self.assertEqual((category, kind, size, state), ("machine", "qcow2", "1.0 GiB", "ready"))
        self.assertTrue(label.isascii() and len(label) <= 42)
        self.assertNotIn(str(self.base), "".join(lines))

    def test_only_the_directory_dialog_supplies_the_library_and_save_defaults(self):
        with patch("chooser._dialog", return_value=os.fsencode(self.folder) + b"\n") as dialog:
            self.assertEqual(choose_library(), str(self.folder))
            self.assertIn("--directory", dialog.call_args.args)
            dialog.return_value = None
            self.assertIsNone(choose_machine(self.folder))
            self.assertIn("--filename=" + str(self.folder / "New machine.fission"), dialog.call_args.args)
            self.assertIsNone(choose_library())

    def test_library_picker_accepts_root_and_trailing_slashes_only_on_local_directories(self):
        with patch("chooser._dialog") as dialog:
            for path in ("/", "/Volumes/External disk/"):
                dialog.return_value = os.fsencode(path) + b"\n"
                self.assertEqual(choose_library(), path)
            for output in (b"//server/\n", b"relative/\n", b"/one/\n/two/\n", b"/one\0/"):
                dialog.return_value = output
                with self.assertRaisesRegex(RuntimeError, "folder"):
                    choose_library()

    def test_ambiguous_labels_require_confirmation_of_the_original_filename(self):
        first = Row("Foo|A.fission", "machine", "raw", 512, "ready")
        second = Row("Foo\nA.fission", "machine", "raw", 512, "ready")
        literal = Row("Foo?A [1].fission", "machine", "raw", 512, "ready")
        rows = [first, literal] + [Row(f"{n}.fission", "machine", "raw", 512, "ready") for n in range(4)] + [second]
        with patch("chooser._dialog", return_value=None) as dialog:
            result, lines = self.review(rows, b"review 1 machine 2 1\n")
            self.assertEqual(result, (LibraryView("machine", 2, True), "refresh", None))
            self.assertEqual([line.split("|")[1] for line in (lines[1], lines[2], lines[-1])],
                             ["Foo?A [2]", "Foo?A [1]", "Foo?A [3]"])
            self.assertIn("--default-cancel", dialog.call_args.args)
            self.assertIn("--no-markup", dialog.call_args.args)
            self.assertIn(ascii(second.name), dialog.call_args.args[-1])
            dialog.return_value = b""
            self.assertIs(self.review(rows, b"review 1 all 1 0\n")[0][2], first)
            self.assertIn(ascii(first.name), dialog.call_args.args[-1])
            self.assertIs(self.review(rows, b"review 2 all 1 0\n")[0][2], literal)
            self.assertEqual(dialog.call_count, 2)

    def test_truncated_names_keep_distinct_bounded_labels(self):
        rows = [Row("x" * 40 + str(n) + "z" * 40 + ".fission", "machine", "raw", 512, "ready")
                for n in range(12)]
        _, lines = self.review(rows, b"cancel\n")
        labels = {line.split("|")[1] for line in lines[1:]}
        self.assertEqual(len(labels), len(rows))
        self.assertEqual(max(map(len, labels)), 42)

    def test_cli_inventory_with_no_sdk_and_no_qemu(self):
        unusual = self.machine.rename(self.folder / "City\nLab | β.fission")
        (self.base / "python3").symlink_to(sys.executable)
        env = dict(PATH=str(self.base), TMPDIR=str(self.base), HOME=str(self.base))
        for option in ([], ["--json"]):
            proc = subprocess.run([LAUNCHER, *option, "library", self.folder], capture_output=True, env=env,
                                  text=True, check=True, timeout=20)
            if option:
                result = json.loads(proc.stdout)
                self.assertEqual(result["event"], "library")
                self.assertEqual(result["items"], [dict(name=unusual.name, category="machine",
                                                         capacity=512, state="ready", kind="raw")])
            else:
                self.assertEqual(len(proc.stdout.splitlines()), 2)
                self.assertIn(ascii(unusual.name), proc.stdout)
        for argv in (["library"], ["--json", "library", self.folder, "--window"]):
            proc = subprocess.run([LAUNCHER, *argv], env=env, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode, 2)

    def test_cli_lists_iso_firmware_without_an_sdk_or_provider(self):
        disc = self.folder / "Installer.iSo"
        disc.write_bytes(hybrid_disc(efi=True))
        (self.folder / "Invalid.iso").touch()
        (self.base / "python3").symlink_to(sys.executable)
        env = dict(PATH=str(self.base), TMPDIR=str(self.base), HOME=str(self.base))
        for option in ([], ["--json"]):
            output = subprocess.check_output([LAUNCHER, *option, "library", self.folder], env=env,
                                             text=True, timeout=20)
            if option:
                ready, invalid, machine = json.loads(output)["items"]
                self.assertEqual(ready, dict(category="iso", name=disc.name, capacity=disc.stat().st_size,
                                             kind="iso", state="ready", boot_modes=["uefi"]))
                self.assertEqual(invalid["boot_modes"], [])
                self.assertNotIn("boot_modes", machine)
            else:
                self.assertIn("UEFI", output.splitlines()[1])
                self.assertIn("unavailable", output.splitlines()[2])

    def window(self, responder):
        args = Namespace(directory=self.folder, assistant=None, requests=False)
        plan = dict(profile="anomalous", memory_mib=256, cpus=1, accelerator="tcg")
        with open_library(self.folder) as library, patch.dict(os.environ, DISPLAY=":private"), \
                patch("startup._display", side_effect=responder), patch("startup.desktop_commands", return_value=([], [])), \
                patch.object(host, "session_planner", return_value=Mock(return_value=plan)), \
                patch("chooser.show_error") as error, patch("desk.run_desk") as guest:
            host.open_graphical(args, None, self.base, None, Mock(), library=library)
        guest.assert_not_called()
        return error

    def test_changed_item_returns_to_library_without_setup(self):
        replies = iter([b"review 1 all 1 0\n", b"cancel\n"])

        def respond(command, scratch, fields, mode):
            self.assertEqual(mode, "library")
            reply = next(replies)
            if reply.startswith(b"review"):
                disk = self.machine / "disk.img"
                disk.rename(self.base / "old.img")
                disk.write_bytes(self.disk.read_bytes())
                disk.chmod(0o600)
            return reply

        error = self.window(respond)
        self.assertIn("changed", error.call_args.args[0])

    def test_damaged_preferences_release_the_lock_and_leave_other_rows_usable(self):
        (self.machine / "preferences").mkdir(mode=0o700)
        with open_media(self.disk) as media, create_machine(self.folder / "Other.fission", media, media.size):
            pass
        replies = iter([b"review 1 all 1 0\n", b"review 2 all 1 0\n", b"cancel\n", b"cancel\n"])
        calls = []

        def respond(command, scratch, fields, mode="setup"):
            calls.append(mode)
            with open_machine(self.machine):
                pass
            if mode == "setup":
                self.assertEqual(fields[4], "Other.fission")
            return next(replies)

        error = self.window(respond)
        error.assert_called_once()
        self.assertIn("settings.bin", error.call_args.args[0])
        self.assertEqual(calls, ["library", "library", "setup", "library"])

    def test_setup_holds_original_lock_and_refreshes_after_cancel(self):
        calls = []

        def respond(command, scratch, fields, mode="setup"):
            calls.append(mode)
            if mode == "setup":
                self.assertEqual((fields[4], fields[9], fields[10]), ("Local.fission", 1, "saved"))
                with self.assertRaisesRegex(ValueError, "in use"), open_machine(self.machine):
                    self.fail("Setup released the selected machine")
            else:
                with open_machine(self.machine):
                    pass
                if len(calls) == 1:
                    return b"review 1 machine 1 1\n"
                self.assertIn("|machine|1|1\n", fields[0])
            return b"cancel\n"

        with patch.object(host, "selected_media", side_effect=AssertionError("Reopened a display path")):
            self.window(respond).assert_not_called()
        self.assertEqual(calls, ["library", "setup", "library"])
