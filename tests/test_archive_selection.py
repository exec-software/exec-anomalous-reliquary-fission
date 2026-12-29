# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Pinned desktop archive operations and per-export consent."""

from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import archives
from archives import export_archive, open_archive, restore_archive, verify_archive
from machine import create_machine, create_snapshot, open_machine, open_snapshot
from media import open_media
from test_media import bios_disk


def output_mode(mode=0o755):
    """Model a removable drive that sets the mode of each new file."""
    create = tempfile.mkstemp

    def on_drive(*args, **kwargs):
        fd, path = create(*args, **kwargs)
        os.fchmod(fd, mode)
        return fd, path

    return patch("archives.tempfile.mkstemp", on_drive)


class ArchiveSelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.machine = self.root / "Lab.fission"
        self.folder = self.root / "External drive"
        self.folder.mkdir()
        self.archive = self.folder / "Lab.fission-archive"
        self.target = self.root / "Recovered.fission"
        path = self.root / "installer.img"
        path.write_bytes(bios_disk())
        with open_media(path) as image, create_machine(self.machine, image, image.size):
            pass

    def test_export_uses_locked_machine_and_restore_holds_new_disk(self):
        with open_machine(self.machine) as disk:
            with self.assertRaisesRegex(ValueError, "in use"), open_machine(self.machine):
                self.fail("The reviewed machine was unlocked")
            info = export_archive(disk, self.archive, confirm_shared=self.fail)
        with open_archive(self.archive) as review:
            self.assertEqual((review.kind, review.size, review.digest, review.archive_bytes),
                             ("raw", len(bios_disk()), info.digest, self.archive.stat().st_size))
            self.assertEqual(verify_archive(review), info)
            with restore_archive(self.target, review) as recovered:
                self.assertTrue(recovered.persistent)
                self.assertEqual(os.pread(recovered.fd, recovered.size, 0), bios_disk())
                with self.assertRaisesRegex(ValueError, "in use"), open_machine(self.target):
                    self.fail("The recovered machine was unlocked")
        with open_machine(self.target):
            pass

    def test_snapshot_export_holds_selection_and_rechecks_digest(self):
        snapshot = self.root / "Rollback.fission-snapshot"
        with open_machine(self.machine) as disk:
            digest = create_snapshot(snapshot, disk)
        with open_snapshot(snapshot) as disk:
            self.assertEqual(export_archive(disk, self.archive).digest, digest)
            (snapshot / "disk.img").write_bytes(bytes(512))
            with self.assertRaisesRegex(ValueError, "checksum"):
                export_archive(disk, self.folder / "Damaged.fission-archive")
        self.assertEqual(list(self.folder.iterdir()), [self.archive])

    def test_confirmation_depends_on_read_access(self):
        with open_machine(self.machine) as disk:
            for mode in (0o711, 0o640, 0o604):
                with self.subTest(mode=oct(mode)), output_mode(mode):
                    confirm = Mock(return_value=True)
                    export_archive(disk, self.archive, confirm_shared=confirm)
                    self.assertEqual(confirm.call_count, int(mode != 0o711))
                    self.archive.unlink()

    def test_cancel_keeps_candidate_empty_and_permission_is_one_use(self):
        events = []

        def confirm(destination):
            self.assertEqual(destination, self.archive)
            candidate, = self.folder.iterdir()
            self.assertEqual(candidate.read_bytes(), b"")
            events.append("question")
            return events.count("question") == 2

        @contextmanager
        def progress(message):
            events.append("begin")
            yield
            events.append("end")

        with open_machine(self.machine) as disk, output_mode():
            for expected in (False, True, False):
                info = export_archive(disk, self.archive, confirm_shared=confirm, progress=progress,
                                      recheck=lambda: events.append("recheck"))
                self.assertEqual(info is not None, expected)
                if expected:
                    self.archive.unlink()
                self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(events, ["question", "question", "begin", "recheck", "end", "question"])

    def test_writable_output_and_revoked_registration_never_write(self):
        confirm = Mock(return_value=True)
        with open_machine(self.machine) as disk, patch("archives._write_archive") as write:
            with output_mode(0o777), self.assertRaisesRegex(ValueError, "modify"):
                export_archive(disk, self.archive, confirm_shared=confirm)
            confirm.assert_not_called()
            with output_mode(), self.assertRaisesRegex(ValueError, "revoked"):
                export_archive(disk, self.archive, confirm_shared=confirm,
                               recheck=Mock(side_effect=ValueError("revoked")))
            confirm.assert_called_once_with(self.archive)
            write.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_parent_moved_during_prompt_stops_before_writing(self):
        moved = self.root / "Moved"

        def move(destination):
            self.folder.rename(moved)
            self.folder.mkdir()
            return True

        with open_machine(self.machine) as disk, output_mode(), patch("archives._write_archive") as write:
            with self.assertRaisesRegex(ValueError, "destination changed"):
                export_archive(disk, self.archive, confirm_shared=move)
            write.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(list(moved.iterdir()), [])

    def test_candidate_replaced_during_prompt_preserves_replacement(self):
        original = self.root / "Original"

        def replace(destination):
            candidate, = self.folder.iterdir()
            candidate.rename(original)
            candidate.write_bytes(b"replacement")
            return True

        with open_machine(self.machine) as disk, output_mode(), patch("archives._write_archive") as write:
            with self.assertRaisesRegex(ValueError, "replaced"):
                export_archive(disk, self.archive, confirm_shared=replace)
            write.assert_not_called()
        self.assertEqual(original.read_bytes(), b"")
        other, = self.folder.iterdir()
        self.assertEqual(other.read_bytes(), b"replacement")

    def test_changed_disk_during_prompt_aborts_before_writing(self):
        def change(destination):
            (self.machine / "disk.img").write_bytes(bytes(512))
            return True

        with open_machine(self.machine) as disk, output_mode(), patch("archives._write_archive") as write:
            with self.assertRaisesRegex(ValueError, "changed"):
                export_archive(disk, self.archive, confirm_shared=change)
            write.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_closed_selection_and_replaced_archive_refuse_restore(self):
        with open_machine(self.machine) as disk:
            export_archive(disk, self.archive)
        with open_archive(self.archive) as expired:
            pass
        with open_archive(self.archive) as review:
            with self.assertRaisesRegex(ValueError, "expired"):
                verify_archive(expired)
            replacement = self.folder / "replacement"
            replacement.write_bytes(self.archive.read_bytes())
            replacement.replace(self.archive)
            with self.assertRaisesRegex(ValueError, "changed"), restore_archive(self.target, review):
                self.fail("Recovered after a replacement")
        self.assertFalse(self.target.exists())

    def test_header_checked_before_and_after_despite_coarse_timestamps(self):
        with open_machine(self.machine) as disk:
            export_archive(disk, self.archive)
        with open_archive(self.archive) as review, patch("archives._version", return_value=review.version):
            expand = archives._expand

            def damage(*args):
                expand(*args)
                with self.archive.open("r+b") as stream:
                    stream.write(b"X")

            with patch("archives._expand", damage), self.assertRaisesRegex(ValueError, "changed"):
                with restore_archive(self.target, review):
                    self.fail("Published despite an altered header")
            self.assertFalse(self.target.exists())
            with patch("archives._expand") as unpack, self.assertRaisesRegex(ValueError, "changed"):
                verify_archive(review)
            unpack.assert_not_called()
