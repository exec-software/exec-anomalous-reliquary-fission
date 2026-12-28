# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check per-user application entries without touching an installed desktop."""

from contextlib import nullcontext
from dataclasses import replace
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from catalogue import COMMANDS, Registration, Selection
from launcher import ENTRY, _binding, _entry, pinned, shortcut


class LauncherTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.prefix = self.base / "Fission build"
        self.store = self.base / "Cards 100% ready"
        self.data = self.base / "User data"
        self.entry = self.data / "applications" / ENTRY
        env = patch.dict(os.environ, HOME=str(self.base), XDG_DATA_HOME=str(self.data))
        env.start()
        self.addCleanup(env.stop)
        edition = Selection(3, "a" * 64, "b" * 64, 500, tuple(COMMANDS))
        self.reg = Registration(self.prefix, self.store, edition, ((1, 2), (1, 3), (1, 4), 100, b"private"))
        for target, value in (("launcher.opening", self.reg), ("catalogue.Registration.current", True),
                              ("catalogue.Registration.dispatch_lock", nullcontext())):
            context = patch(target, return_value=value)
            self.addCleanup(context.stop)
            context.start()

    def test_pin_is_private_idempotent_and_does_not_replace_the_direct_launcher(self):
        direct = self.entry.with_name("org.anomalous.fission.desktop")
        direct.parent.mkdir(parents=True)
        direct.write_bytes(b"direct")
        self.assertEqual(shortcut(self.prefix, self.store), self.entry)
        before = self.entry.stat()
        self.assertEqual(stat.S_IMODE(before.st_mode), 0o600)
        shortcut(self.prefix, self.store)
        self.assertEqual(self.entry.stat().st_ino, before.st_ino)
        self.assertEqual(pinned(self.prefix, self.store, _binding(self.reg)), self.reg)
        with patch("launcher.opening", side_effect=AssertionError("must work after withdrawal")):
            shortcut(self.prefix, self.store, remove=True)
        self.assertEqual(list(self.entry.parent.iterdir()), [direct])
        self.assertEqual(direct.read_bytes(), b"direct")
        with self.assertRaises(FileNotFoundError):
            pinned(self.prefix, self.store, _binding(self.reg))

    def test_default_data_home_uses_this_users_home(self):
        del os.environ["XDG_DATA_HOME"]
        path = shortcut(self.prefix, self.store)
        self.assertEqual(path, self.base / ".local/share/applications" / ENTRY)

    def test_application_paths_must_be_separate_absolute_and_free_of_links(self):
        self.data.symlink_to(self.base, target_is_directory=True)
        for path in (Path("relative"), self.prefix, self.store, self.base / "Lab.fission", self.data):
            with self.subTest(path=path), patch.dict(os.environ, XDG_DATA_HOME=str(path)), \
                    self.assertRaises((ValueError, OSError)):
                shortcut(self.prefix, self.store)
        self.assertEqual(list(self.base.iterdir()), [self.data])

    def test_parent_references_cannot_hide_a_symlink_in_the_catalogue_path(self):
        self.store.mkdir()
        shortcut(self.prefix, self.store)
        alias = self.base / "alias"
        alias.symlink_to(self.store, target_is_directory=True)
        path = alias / ".." / self.store.name
        for remove in (False, True):
            with self.assertRaises(OSError):
                shortcut(self.prefix, path, remove=remove)
        self.assertTrue(self.entry.is_file())

    def test_refuse_unsafe_exec_and_quote_field_codes_as_literals(self):
        raw = _entry(self.prefix, self.base / '100% %u "Q" $HOME', _binding(self.reg)).decode()
        command, = [line for line in raw.splitlines() if line.startswith("Exec=")]
        self.assertIn(r'100%% %%u \\"Q\\" \\$HOME', command)
        self.assertNotIn("MimeType", raw)
        for component in ("odd=name", "50% off", "bad\nname", "bad\tname"):
            with self.subTest(component=component), self.assertRaises(ValueError):
                _entry(self.base / component, self.store, _binding(self.reg))
        with self.assertRaises(ValueError):
            _entry(self.prefix, self.base / "bad\nname", _binding(self.reg))

    def test_edited_foreign_or_linked_entries_are_never_replaced_or_removed(self):
        shortcut(self.prefix, self.store)
        original = self.entry.read_bytes()
        for kind in ("edit", "symlink", "hardlink", "public", "fifo", "directory"):
            with self.subTest(kind=kind):
                self.entry.unlink()
                if kind == "edit":
                    self.entry.write_bytes(original.replace(b"Terminal=false", b"Terminal=true"))
                    self.entry.chmod(0o600)
                elif kind == "symlink":
                    self.entry.symlink_to(self.base / "absent")
                elif kind == "hardlink":
                    copy = self.base / "copy"
                    copy.write_bytes(original)
                    copy.chmod(0o600)
                    os.link(copy, self.entry)
                elif kind == "public":
                    self.entry.write_bytes(original)
                    self.entry.chmod(0o644)
                elif kind == "fifo":
                    os.mkfifo(self.entry, 0o600)
                else:
                    self.entry.mkdir()
                before = self.entry.lstat()
                for remove in (True, False):
                    with self.assertRaises((OSError, ValueError)):
                        shortcut(self.prefix, self.store, remove=remove)
                with self.assertRaises((OSError, ValueError)):
                    pinned(self.prefix, self.store, _binding(self.reg))
                self.assertEqual(before.st_ino, self.entry.lstat().st_ino)
                self.assertEqual(before.st_ctime_ns, self.entry.lstat().st_ctime_ns)
                self.assertEqual(list(self.entry.parent.iterdir()), [self.entry])

    def test_registration_and_shortcut_must_both_match(self):
        shortcut(self.prefix, self.store)
        binding = _binding(self.reg)
        for new in (replace(self.reg, edition=replace(self.reg.edition, revision=4)),
                    replace(self.reg, edition=replace(self.reg.edition, digest="c" * 64)),
                    replace(self.reg, edition=replace(self.reg.edition, artifact_sha256="d" * 64)),
                    replace(self.reg, reference=((1, 20), *self.reg.reference[1:]))):
            with self.subTest(new=new), patch("launcher.opening", return_value=new):
                with self.assertRaises(ValueError):
                    pinned(self.prefix, self.store, binding)
                with self.assertRaises(ValueError):
                    shortcut(self.prefix, self.store)
        for name in ("other", "wrong store"):
            with self.assertRaises(ValueError):
                shortcut(self.prefix, self.base / name, remove=True)
        for wrong in ("1" * 64, binding.upper(), "not a binding"):
            with self.assertRaises(ValueError):
                pinned(self.prefix, self.store, wrong)
        self.assertEqual(self.entry.read_bytes(), _entry(self.prefix, self.store, binding))

    def test_no_shortcut_or_stage_after_failed_publication_or_withdrawal(self):
        with patch("catalogue.Registration.current", return_value=False), self.assertRaises(ValueError):
            shortcut(self.prefix, self.store)
        with patch("launcher._publish", side_effect=OSError("busy")), self.assertRaises(OSError):
            shortcut(self.prefix, self.store)
        self.assertEqual(list(self.entry.parent.iterdir()), [])

    def test_removal_while_the_catalogue_worker_runs_cancels_activation(self):
        shortcut(self.prefix, self.store)

        def withdraw(*args):
            shortcut(self.prefix, self.store, remove=True)
            return self.reg

        with patch("launcher.opening", side_effect=withdraw), self.assertRaises((OSError, ValueError)):
            pinned(self.prefix, self.store, _binding(self.reg))


if __name__ == "__main__":
    unittest.main()
