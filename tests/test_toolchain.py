# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Distinguish an installed SDK from similarly named source units."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from toolchain import has_tools, planner_sdk, sdk_path


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sdk = self.root / "installed tools"
        (self.sdk / "nilstd").mkdir(parents=True)
        (self.sdk / "nilstd/prelude.ny").touch()
        for tool in ("nilbuild", "nilcompiler", "nilinterpreter"):
            (self.sdk / tool).touch(mode=0o700)

    def test_source_directories_do_not_count_as_executables(self):
        source = self.root / "exec-nilf"
        for unit in ("nilbuild", "nilcompiler", "nilinterpreter", "nilassembler", "nillinker", "nilstd"):
            (source / unit).mkdir(parents=True)
            self.assertFalse(has_tools(source, unit))
        status = subprocess.run([ROOT / "fission", "--json", "status"],
                                env=dict(os.environ, NIL_SDK=str(source)),
                                capture_output=True, timeout=10)
        self.assertEqual(status.returncode, 1)
        self.assertFalse(json.loads(status.stdout)["nil_sdk"])
        target = self.root / "Fission"
        build = subprocess.run([ROOT / "code/package.py", target],
                               env=dict(os.environ, NIL_SDK=str(source)),
                               capture_output=True, timeout=10)
        self.assertEqual(build.returncode, 2)
        self.assertIn(b"installed NIL SDK", build.stderr)
        self.assertFalse(target.exists())

    def test_installed_sdk_link_resolves_one_generation(self):
        active = self.root / "sdk"
        active.symlink_to(self.sdk, target_is_directory=True)
        with patch.dict(os.environ, NIL_SDK=str(active)):
            selected = sdk_path(self.root)
        self.assertEqual(selected, self.sdk)
        self.assertTrue(planner_sdk(selected))
        (selected / "nilstd/prelude.ny").unlink()
        self.assertFalse(planner_sdk(selected))

    def test_partial_local_install_and_explicit_override(self):
        local = self.root / ".execute/djinn-runtime/nil-sdk/bin"
        local.mkdir(parents=True)
        (local / "nilbuild").mkdir()
        with patch.dict(os.environ, NIL_SDK="", PATH=str(self.sdk)):
            self.assertFalse(planner_sdk(local))
            self.assertEqual(sdk_path(self.root), self.sdk)
            self.assertTrue(planner_sdk(sdk_path(self.root)))
            os.environ["NIL_SDK"] = str(local)
            self.assertEqual(sdk_path(self.root), local)
            self.assertFalse(planner_sdk(sdk_path(self.root)))

    def test_regular_file_must_be_executable(self):
        tool = self.sdk / "nilcompiler"
        tool.unlink()
        tool.touch(mode=0o600)
        self.assertFalse(planner_sdk(self.sdk))
        tool.chmod(0o700)
        self.assertTrue(planner_sdk(self.sdk))
