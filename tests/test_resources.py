# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""The host binds an optional private Dimension store to a locked machine."""

from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from machine import create_machine, open_machine
from media import open_media
from resources import Defaults, Resources


class ResourceTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.image = self.root / "input.img"
        self.image.write_bytes(bytes(510) + b"\x55\xaa")
        self.path = self.root / "Lab.fission"
        self.source = stack.enter_context(open_media(self.image))
        self.machine = stack.enter_context(create_machine(self.path, self.source, 512))
        self.folder = self.path / "preferences"
        self.resources = Resources(self.root, None, self.root, self.root)
        self.plan = dict(memory_mib=384, cpus=2)

    def test_ordinary_launch_reset_and_legacy_reads_need_no_worker(self):
        with patch("resources.subprocess.run") as run:
            self.assertEqual(self.resources.read(self.source), Defaults())
            self.assertEqual(self.resources.read(self.machine), Defaults())
            self.assertEqual(self.resources.save(self.machine, Defaults()), Defaults())
            with self.assertRaises(ValueError):
                self.resources.save(self.source, Defaults(), self.plan)
            run.assert_not_called()
        self.assertEqual({p.name for p in self.path.iterdir()}, {"disk.img", "machine.fission"})

    def test_first_save_pins_the_reviewed_directory_and_passes_no_disk(self):
        moved = self.root / "Moved.fission"
        self.path.rename(moved)
        self.path.mkdir(mode=0o700)

        def complete(command, **kwargs):
            folder, = kwargs["pass_fds"]
            self.assertNotEqual(folder, self.machine.fd)
            self.assertEqual(command[-4:], [f"/proc/self/fd/{folder}/.", "create", "0", "384:2:tcg"])
            for name in ("settings.bin", "settings.lock"):
                os.close(os.open(name, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=folder))
            return subprocess.CompletedProcess(command, 0, b"ok 1 384:2:tcg\n")

        with patch("resources.subprocess.run", side_effect=complete):
            saved = self.resources.save(self.machine, Defaults(), self.plan, "tcg")
        self.assertEqual(saved, Defaults(1, "384", "2", "tcg"))
        self.assertEqual(list(self.path.iterdir()), [])
        self.assertTrue((moved / "preferences/settings.bin").is_file())
        with self.assertRaisesRegex(ValueError, "already in use"), open_machine(moved):
            self.fail("Released the machine during a settings write")

    def test_unconfirmed_first_save_leaves_no_store(self):
        for reply in (b"", b"ok 1 32:1:auto\n", b"ok 1 384:2:kvm\n", b"ok 2 384:2:auto\n",
                      b"ok 1 384:2:auto\nextra", b"ok 1 384:2:auto\n"):
            result = subprocess.CompletedProcess([], 0, reply)
            with self.subTest(reply=reply), patch("resources.subprocess.run", return_value=result), \
                    self.assertRaises((ValueError, OSError)):
                self.resources.save(self.machine, Defaults(), self.plan)
            self.assertEqual({p.name for p in self.path.iterdir()}, {"disk.img", "machine.fission"})

    def test_never_reinitialize_or_follow_an_invalid_store(self):
        target = self.root / "other"
        target.mkdir(mode=0o700)
        with patch("resources.subprocess.run") as run:
            self.folder.symlink_to(target)
            with self.assertRaises(OSError):
                self.resources.read(self.machine)
            self.folder.unlink()
            self.folder.mkdir(mode=0o700)
            with self.assertRaises(FileNotFoundError):
                self.resources.read(self.machine)
            binary = self.folder / "settings.bin"
            binary.symlink_to(self.image)
            with self.assertRaises(ValueError):
                self.resources.read(self.machine)
            binary.unlink()
            binary.touch(mode=0o600)
            lock = self.folder / "settings.lock"
            lock.touch(mode=0o600)
            os.link(lock, target / "alias")
            with self.assertRaises(ValueError):
                self.resources.read(self.machine)
            run.assert_not_called()

    def test_explicit_auto_only_overrides_the_requested_field(self):
        saved = Defaults(5, "320", "2", "tcg")
        planner = Mock()
        saved.plan(planner, "raw", True, memory="auto")
        planner.assert_called_once_with("plan", "raw", "auto", "2", "tcg", "available")
        saved.plan(planner, "raw", False, cpus="1", accel="auto")
        planner.assert_called_with("plan", "raw", "320", "1", "auto", "unavailable")
