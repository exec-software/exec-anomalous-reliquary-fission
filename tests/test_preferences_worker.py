# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise the private Ny settings worker across separate processes."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_admission import ROOT, find_sdk
from toolchain import has_tools


class PreferencesWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        kit = Path(os.getenv("DIMENSION_ROOT") or ROOT.parent / "exec-anomalous-dimension").resolve()
        module = kit / "code/anomalous.settings/open.ny"
        if not module.is_file() or not os.access(kit / "dimension", os.X_OK):
            raise unittest.SkipTest("Set DIMENSION_ROOT to a kit with anomalous.settings")
        if not all(shutil.which(tool) for tool in ("bash", "jq")):
            raise unittest.SkipTest("Dimension builds need bash and jq")
        sdk = find_sdk(kit)
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        work = Path(temp.name)
        source = ROOT / "code/preferences.ny"
        program = work / "preferences.nil"
        if not has_tools(sdk, "nilassembler", "nillinker"):
            raise unittest.SkipTest("Native settings checks need nilassembler and nillinker")
        obj = work / "preferences.o"
        native = work / "preferences.native"
        env = dict(os.environ, NIL_SDK=str(sdk), NIL_STDLIB_PATH=str(sdk / "nilstd"))
        for command in (
            [kit / "dimension", "build", source, program, "anomalous.settings"],
            [sdk / "nilassembler", "-o", obj, program],
            [sdk / "nillinker", "-o", native, obj],
        ):
            subprocess.run(command, cwd=work, env=env, check=True, stdout=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, timeout=90)
        cls.vm = [sdk / "nilinterpreter", "--no-ai", "--strict-bounds", program, "--"]
        moved = work / "relocated worker"
        native.rename(moved)
        cls.native = [moved]

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.store = self.home / "settings"
        self.store.mkdir(mode=0o700)
        self.directory = os.open(self.store, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        self.addCleanup(os.close, self.directory)

    def invoke(self, command, *args, expect=None):
        path = f"/proc/self/fd/{self.directory}/."
        result = subprocess.run([*command, path, *args], pass_fds=(self.directory,), cwd=self.home,
                                env={"PATH": os.defpath, "HOME": str(self.home)}, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=10)
        if expect is None:
            self.assertEqual((result.returncode, result.stdout, result.stderr),
                             (1, b"", b"Machine settings unavailable.\n"))
        else:
            self.assertEqual((result.returncode, result.stdout, result.stderr),
                             (0, f"ok {expect}\n".encode("ascii"), b""))

    def test_versions_survive_worker_restart_and_directory_rename(self):
        self.invoke(self.vm, "read")
        self.assertEqual(list(self.store.iterdir()), [])
        self.invoke(self.native, "create", "0", "64:1:auto", expect="1 64:1:auto")
        self.invoke(self.vm, "create", "0", "128:2:tcg")
        pinned = self.home / "moved"
        self.store.rename(pinned)
        self.store.mkdir(mode=0o700)
        self.invoke(self.vm, "read", expect="1 64:1:auto")
        self.invoke(self.vm, "write", "1", "16384:8:auto", expect="2 16384:8:auto")
        self.invoke(self.native, "write", "1", "defaults")
        self.invoke(self.native, "read", expect="2 16384:8:auto")
        self.invoke(self.native, "write", "2", "defaults", expect="3 defaults")
        self.invoke(self.vm, "read", expect="3 defaults")
        self.invoke(self.vm, "write", "3", "768:3:auto", expect="4 768:3:auto")
        self.invoke(self.native, "read", expect="4 768:3:auto")
        self.assertEqual(list(self.store.iterdir()), [])
        self.assertEqual({p.name for p in pinned.iterdir()}, {"settings.lock", "settings.bin"})

    def test_refuse_noncanonical_requests_before_creating_a_store(self):
        for value in ("defaults", "63:1:auto", "16385:1:auto", "064:1:auto", "64:0:auto", "64:9:auto",
                      "64:01:auto", "64:1:kvm", "64:1:auto:", "64:1:tcg\n", "64:1:auto|", "64:1: tcg"):
            with self.subTest(value=value):
                self.invoke(self.native, "create", "0", value)
        for args in ((), ("read", "extra"), ("create", "00", "256:1:auto"), ("create", "1", "256:1:auto"),
                     ("write", "0", "64:1:tcg"), ("start", "0", "64:1:auto"), ("create", "0")):
            with self.subTest(args=args):
                self.invoke(self.vm, *args)
        self.assertEqual(list(self.store.iterdir()), [])

    def test_damaged_or_semantically_invalid_data_is_never_reset(self):
        self.invoke(self.vm, "create", "0", "512:3:tcg", expect="1 512:3:tcg")
        path = self.store / "settings.bin"
        saved = path.read_bytes()
        # A valid Dimension checksum is insufficient to validate a Fission resource choice.
        body = saved[:-64].replace(b"512:3:tcg", b"512:9:tcg")
        self.assertNotEqual(body, saved[:-64])
        # A valid legacy text value may contain a NUL. The portable
        # reader must reject it cleanly before constructing native text.
        nul = saved[:-64].replace(b"512:3:tcg", b"512:3:\x00cg")
        for data in (saved[:-1], body + hashlib.sha256(body).hexdigest().encode("ascii"),
                     nul + hashlib.sha256(nul).hexdigest().encode("ascii")):
            path.write_bytes(data)
            self.invoke(self.native, "read")
            self.invoke(self.vm, "write", "1", "defaults")
            self.assertEqual(path.read_bytes(), data)
