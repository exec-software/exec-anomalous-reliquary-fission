# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Review, installation and launch boundaries for one disposable Android device."""

import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import android


class ApkReviewTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.file = self.root / "new build.APK"
        self.content = b"PK\x03\x04" + bytes(1024 * 1024 + 7)
        self.file.write_bytes(self.content)
        self.digest = hashlib.sha256(self.content).hexdigest()

    def test_sealed_snapshot_survives_rebuild_and_closes_after_review(self):
        with android.prepare_apk(self.file, self.digest.upper()) as apk:
            self.assertEqual((apk.name, apk.size, apk.sha256), (self.file.name, len(self.content), self.digest))
            self.file.unlink()
            self.file.write_bytes(b"replacement")
            with apk.reader() as first, apk.reader() as second:
                self.assertEqual(first.read(), self.content)
                self.assertEqual(second.read(), self.content)
            with self.assertRaises(PermissionError):
                os.pwrite(apk._source.fileno(), b"changed", 0)
        with self.assertRaises(ValueError):
            apk.reader()

    def test_preflight_rejects_invalid_digest_and_file_type(self):
        for digest in ("0" * 64, self.digest + "\n", "", "../"):
            with self.assertRaises(ValueError), android.prepare_apk(self.file, digest):
                self.fail("wrong digest accepted")
        for name in ("empty.apk", "bad.apk", "image.zip", "link.apk", "pipe.apk", "folder.apk",
                     "huge.apk", "control\n.apk"):
            path = self.root / name
            if name == "link.apk":
                path.symlink_to(self.file)
            elif name == "pipe.apk":
                os.mkfifo(path)
            elif name == "folder.apk":
                path.mkdir()
            elif name == "huge.apk":
                with path.open("wb") as f:
                    f.truncate(android._MAX_APK + 1)
            else:
                path.write_bytes(b"" if name == "empty.apk" else b"wrong")
            with self.assertRaises(ValueError), android.prepare_apk(path):
                self.fail(name)
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises(OSError), android.prepare_apk(alias / self.file.name):
            self.fail("linked parent accepted")

    def test_mutating_source_cannot_change_the_snapshot_during_copy(self):
        digest = hashlib.sha256()
        def update(block):
            digest.update(block)
            self.file.write_bytes(b"changed")
        with patch("android.hashlib.sha256") as factory:
            factory.return_value.update.side_effect = update
            with self.assertRaisesRegex(ValueError, "changed"), android.prepare_apk(self.file):
                self.fail("source changed")
