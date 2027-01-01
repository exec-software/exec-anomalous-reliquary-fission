# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private image references must never become unchecked launch paths."""

import hashlib
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import hub
import hub_window
from provider import Refused
from resources import Defaults
from startup import LibraryView
from machine import create_machine, open_machine
from media import open_media
from test_media import bios_disk, hybrid_disc, qcow_header


class HubTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.store = self.root / "private"
        self.disk = self.root / "raw.img"
        self.disk.write_bytes(bios_disk())

    def test_cross_folder_without_copy_or_path_disclosure(self):
        self.assertEqual(hub.scan(self.store), ())
        self.assertFalse(self.store.exists())
        second = self.root / "other"
        second.mkdir()
        disc = second / "installer.iso"
        disc.write_bytes(hybrid_disc(efi=True))
        image = second / "dev.qcow2"
        image.write_bytes(qcow_header())
        for platform, path in (("windows", disc), ("anomalous", self.disk), ("linux", image)):
            hub.add(self.store, platform, path, platform)
        rows = hub.scan(self.store)
        self.assertEqual([row.kind for row in rows], ["qcow2", "raw", "iso"])
        self.assertEqual(rows[0].size, 1 << 24)
        self.assertEqual(rows[2].modes, ("uefi",))
        self.assertNotIn(str(self.root), json.dumps([r.inventory() for r in rows]))
        for row in rows:
            with hub.open_item(self.store, row) as media:
                self.assertFalse(media.persistent)
                self.assertTrue(os.path.samefile(row.entry.path, media.fd))
            hub.forget(self.store, row.entry)
            self.assertTrue(Path(row.entry.path).is_file())
            with self.assertRaises(ValueError), hub.open_item(self.store, row):
                self.fail("forgotten row")
        self.assertEqual(hub.entries(self.store), ())
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.store / "images.json").stat().st_mode & 0o777, 0o600)

    def test_recheck_after_picker_requires_current_reference_and_path(self):
        entry = hub.add(self.store, "linux", self.disk, "Disk")
        row = hub.inspect(entry)
        with hub.open_item(self.store, row) as media:
            self.disk.rename(self.root / "moved")
            self.disk.write_bytes(bios_disk())
            with self.assertRaises(ValueError):
                hub.recheck(self.store, row, media)
        entry2 = hub.add(self.store, "linux", self.disk, "New")
        row2 = hub.inspect(entry2)
        with hub.open_item(self.store, row2) as media:
            hub.forget(self.store, entry2)
            with self.assertRaises(ValueError):
                hub.recheck(self.store, row2, media)

    def test_slots_are_resolved_against_the_displayed_page(self):
        rows = [hub.Item("Guest " + str(i), "linux", "review", "raw") for i in range(8)]
        rows += [hub.Item("Cold boot", "android", "emulator", "sdk")]
        with patch("hub_window._display", return_value=b"review 2 linux 2 1\n") as display:
            selected = hub_window.choose([], self.root, rows, LibraryView("linux", 3))
            self.assertEqual(selected, (LibraryView("linux", 2, True), "review", rows[7]))
            self.assertTrue(display.call_args.args[2][0].startswith("linux|2|0\n"))
            for reply in (b"review 3 linux 2 1\n", b"review 1 ios 1 1\n", b"forget 1 android 1 1\n",
                          b"review 1 windows 3 0\n", b"review ../path all 1 0\n", b"add all 1 0\nextra\n"):
                display.return_value = reply
                with self.assertRaises(Refused):
                    hub_window.choose([], self.root, rows, LibraryView())

    def test_android_requires_confirmation_and_apple_rows_never_boot(self):
        setup = Mock()
        row = hub.Item("android-36/default/x86_64", "android", "emulator", "sdk")
        with patch("hub_window._dialog", side_effect=[None, b""]) as dialog, patch("android.launch") as launch:
            hub_window.review(row, False, setup)
            launch.assert_not_called()
            self.assertIn("--default-cancel", dialog.call_args.args)
            hub_window.review(row, False, setup)
            launch.assert_called_once_with(row.name)
            for platform in hub.APPLE:
                with self.assertRaises(Refused):
                    hub_window.review(hub.Item("Example", platform, "mac-required"), True, setup)
        setup.assert_not_called()

    def test_apk_action_only_resolves_an_sdk_slot_on_the_chosen_page(self):
        rows = [hub.Item("Android installer", "android", "review", "iso",
                         entry=hub.Entry("Android installer", "android", "/disk", 1, 2))]
        rows += [hub.Item(f"android-{i}/default/x86_64", "android", "emulator", "sdk") for i in range(30, 37)]
        rows.append(hub.Item("Laptop", "linux", "review", "raw"))
        with patch("hub_window._display", return_value=b"deploy 2 android 2 1\n") as display:
            self.assertEqual(hub_window.choose([], self.root, rows, LibraryView()),
                             (LibraryView("android", 2, True), "deploy", rows[7]))
            for reply in (b"deploy 1 android 1 0\n", b"deploy 1 linux 1 0\n", b"deploy 3 android 2 0\n",
                          b"deploy 2 android 3 0\n", b"deploy 2 android 1 0 /tmp/app.apk\n",
                          b"deploy 2 android 1 0\nreview 1 android 1 0\n"):
                display.return_value = reply
                with self.assertRaises(Refused):
                    hub_window.choose([], self.root, rows, LibraryView())
        with patch("hub_window._dialog") as dialog:
            with self.assertRaises(Refused):
                hub_window.deploy(rows[0])
            dialog.assert_not_called()

    def test_apk_picker_cancellation_and_multiple_files_never_prepare_or_launch(self):
        row = hub.Item("android-36/default/x86_64", "android", "emulator", "sdk")
        with patch("hub_window._dialog", side_effect=[None, b"/a.apk\n/b.apk\n"]) as dialog, \
                patch("android.prepare_apk") as prepare, patch("android.launch") as launch:
            hub_window.deploy(row)
            self.assertIn("--file-selection", dialog.call_args.args)
            self.assertNotIn("--multiple", dialog.call_args.args)
            with self.assertRaises(RuntimeError):
                hub_window.deploy(row)
            prepare.assert_not_called()
            launch.assert_not_called()

    def test_apk_review_holds_exact_file_through_consent_and_rebuild(self):
        row = hub.Item("android-36/default/x86_64", "android", "emulator", "sdk")
        path = self.root / "Example café.apk"
        original = b"PK\x03\x04" + bytes(23875)
        path.write_bytes(original)
        digest = hashlib.sha256(original).hexdigest()

        def launch(device, *, apk):
            self.assertEqual(device, row.name)
            self.assertEqual(apk.sha256, digest)
            with apk.reader() as reviewed:
                self.assertEqual(reviewed.read(), original)

        def approve(*args):
            if "--file-selection" in args:
                return os.fsencode(path) + b"\n"
            path.write_bytes(b"new build")
            return b""

        setup = Mock()
        with patch("hub_window._display", side_effect=[b"deploy 1 android 1 1\n", b"cancel\n"]) as display, \
                patch("hub_window.inventory", return_value=[row]), \
                patch("android.launch", side_effect=launch) as start, patch("hub_window._dialog") as dialog:
            for refused in (None, b"unexpected"):
                dialog.side_effect = [os.fsencode(path) + b"\n", refused]
                hub_window.deploy(row)
                start.assert_not_called()
                self.assertIn("--default-cancel", dialog.call_args.args)
                self.assertIn("--no-markup", dialog.call_args.args)
                message = dialog.call_args.args[-1]
                for detail in (row.name, ascii(path.name), digest, "23,879 bytes", "offline", "discards"):
                    self.assertIn(detail, message)
                self.assertNotIn(str(path.parent), message)
            dialog.side_effect = approve
            hub_window.present([], self.root, self.store, setup)
            start.assert_called_once()
            with self.assertRaises(ValueError):
                start.call_args.kwargs["apk"].reader()
            setup.assert_not_called()
            self.assertTrue(display.call_args.args[2][0].startswith("android|1|1\n"))
            self.assertNotIn(digest, display.call_args.args[2][0])
            self.assertNotIn(".apk", display.call_args.args[2][0])

    def test_windows_suggestions_only_offer_a_disk_and_keep_saved_resources(self):
        planner = Mock(return_value=dict(memory_mib=4096, cpus=2, accelerator="kvm"))
        row = hub.Item("Installer", "windows", "review", "iso")
        disc = Mock(persistent=False, kind="iso", boot_modes=("bios", "uefi"))
        _, initial, notice = hub_window.suggestions(row, disc, Defaults(), planner, True, False)
        planner.assert_called_once_with("plan", "iso", "4096", "2", "auto", "available")
        self.assertEqual((initial.firmware, initial.capacity, initial.storage), ("uefi", "128", "temporary"))
        self.assertIn("No TPM", notice)
        saved = Defaults(1, "8192", "6", "tcg")
        disk = Mock(persistent=True, kind="raw", boot_modes=("bios", "uefi"))
        _, selected, _ = hub_window.suggestions(row, disk, saved, planner, True, True)
        planner.assert_called_with("plan", "raw", "8192", "6", "tcg", "available")
        self.assertEqual((selected.firmware, selected.storage, selected.dark), ("bios", "saved", True))

    def test_missing_changed_and_replaced_are_distinct(self):
        entry = hub.add(self.store, "anomalous", self.disk, "Guest")
        row = hub.inspect(entry)
        self.disk.write_bytes(bios_disk() * 2)
        with self.assertRaises(ValueError), hub.open_item(self.store, row):
            self.fail("edited selection")
        self.assertEqual(hub.inspect(entry).size, 1024)
        self.disk.rename(self.root / "old")
        self.assertEqual(hub.inspect(entry).state, "missing")
        self.disk.write_bytes(bios_disk())
        self.assertEqual(hub.inspect(entry).state, "replaced")
        with self.assertRaises(ValueError), hub.open_item(self.store, row):
            self.fail("replacement")

    def test_saved_marker_and_lock(self):
        path = self.root / "Lab.fission"
        with open_media(self.disk) as source, create_machine(path, source, 512):
            pass
        entry = hub.add(self.store, "linux", path / "machine.fission", "Lab")
        row = hub.inspect(entry)
        self.assertEqual((row.state, row.kind), ("review", "machine"))
        with hub.open_item(self.store, row) as media:
            self.assertTrue(media.persistent)
            self.assertEqual(hub.inspect(entry).state, "busy")
        with self.assertRaises(ValueError):
            hub.add(self.store, "linux", path / "disk.img", "Other")
        with open_machine(path):
            self.assertEqual(hub.inspect(entry).state, "busy")

    def test_no_apple_or_sdk_image_reaches_the_pc_provider(self):
        with patch("hub.open_media", side_effect=AssertionError("unexpected disk probe")):
            for platform in ("ios", "macos"):
                path = self.root / (platform + ".ipsw")
                path.write_bytes(bios_disk())
                hub.add(self.store, platform, path, platform)
            rows = hub.scan(self.store, ["android-36/google_apis/x86_64"])
            self.assertEqual([row.state for row in rows], ["emulator", "mac-required", "mac-required"])
            for row in rows:
                with self.assertRaises(ValueError), hub.open_item(self.store, row):
                    self.fail("wrong backend")

    def test_invalid_duplicates_special_files_and_symlinks(self):
        for name in ("", "bad|record", "-flag", "name\n", "x" * 41, "../bad"):
            with self.assertRaises(ValueError):
                hub.add(self.store, "linux", self.disk, name)
        hub.add(self.store, "linux", self.disk, "Dev")
        second = self.root / "second"
        second.write_bytes(bios_disk())
        symlink = self.root / "link"
        symlink.symlink_to(second)
        parent = self.root / "parent"
        parent.symlink_to(self.root)
        pipe = self.root / "pipe"
        os.mkfifo(pipe)
        for path, name in ((self.disk, "new"), (second, "DEV"), (symlink, "new"),
                           (parent / "second", "new"), (pipe, "new")):
            with self.assertRaises((OSError, ValueError)):
                hub.add(self.store, "linux", path, name)
        self.assertEqual(len(hub.entries(self.store)), 1)

    def test_hub_cannot_alias_a_bundle_or_deadlock_a_locked_directory(self):
        for path in ("Work.fission", "Work.fission-snapshot/hub"):
            with self.assertRaises(ValueError):
                hub.add(self.root / path, "linux", self.disk, "Test")
        with hub._locked(self.store, write=True):
            with self.assertRaisesRegex(ValueError, "busy"):
                hub.entries(self.store)

    def test_public_directory_and_malformed_or_linked_index_refuse_writes(self):
        self.store.mkdir()
        self.store.chmod(0o755)
        with self.assertRaises(ValueError):
            hub.add(self.store, "linux", self.disk, "Test")
        self.store.chmod(0o700)
        index = self.store / "images.json"
        index.symlink_to(self.disk)
        with self.assertRaises(ValueError):
            hub.add(self.store, "linux", self.disk, "Test")
        self.assertEqual(self.disk.read_bytes(), bios_disk())
        index.unlink()
        for data in ('{}', '{"version":1,"version":1,"images":[]}', '{"version":true,"images":[]}',
                     '{"version":1,"images":[{"command":"x"}]}', 'x' * (hub._MAX_BYTES + 1)):
            index.write_text(data)
            index.chmod(0o600)
            with self.assertRaises(ValueError):
                hub.add(self.store, "linux", self.disk, "Test")
            self.assertEqual(index.read_text(), data)
