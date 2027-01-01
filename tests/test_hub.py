# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private image references must never become unchecked launch paths."""

from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import hub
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
