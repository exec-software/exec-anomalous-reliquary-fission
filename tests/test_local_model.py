# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the offline runner protocol without installing a model or launching bwrap."""

import fcntl
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from local_model import LocalModel


_SPAWN = subprocess.Popen
_HEADER = struct.pack("<4sIQQ", b"GGUF", 3, 1, 1)


class LocalModelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.model = self.base / "private model.gguf"
        self.model.write_bytes(_HEADER + b"original")
        self.runtime = self.base / "llama-completion"
        for path in (self.runtime, self.base / "bwrap"):
            path.touch(mode=0o700)
        environment = patch.dict(os.environ, PATH=str(self.base), FISSION_LLAMA=str(self.runtime))
        environment.start()
        self.addCleanup(environment.stop)
        launcher = patch("local_model.subprocess.Popen", side_effect=self.spawn)
        launcher.start()
        self.addCleanup(launcher.stop)
        self.script = "print('pause')"

    def spawn(self, args, **options):
        # Inspect the exact bwrap handoff, then use a real short-lived child
        # for pipe, deadline, process group and reaping behavior.
        self.assertTrue(options.get("start_new_session"))
        self.args = args
        self.options = options
        self.fd = int(args[args.index("--ro-bind-fd") + 1])
        reader = int(args[args.index("--ro-bind-data") + 1])
        self.assertEqual(set(options["pass_fds"]), {self.fd, reader})
        self.prompt = os.read(reader, 1024)
        self.child = _SPAWN([sys.executable, "-I", "-B", "-c", self.script], **options)
        return self.child

    def open(self):
        runner = LocalModel(self.model)
        self.addCleanup(runner.close)
        return runner

    def result(self, runner):
        deadline = time.monotonic() + 3
        while (label := runner.poll()) is None:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.005)
        self.assertIsNone(runner.poll())
        self.assertTrue(self.child.stdout.closed)
        self.assertIsNotNone(self.child.returncode)
        return label

    def test_invalid_model_or_missing_runtime_does_not_leak_descriptors(self):
        link = self.base / "link"
        link.symlink_to(self.model)
        fifo = self.base / "fifo"
        os.mkfifo(fifo)
        count = len(os.listdir("/proc/self/fd"))
        for path in (link, fifo, self.base, self.runtime, Path("/dev/null")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                LocalModel(path)
        for data in (b"GGUF", bytes(24), struct.pack("<4sIQQ", b"GGUF", 99, 1, 1)):
            self.model.write_bytes(data)
            with self.assertRaises(ValueError):
                LocalModel(self.model)
        self.model.write_bytes(_HEADER)
        (self.base / "bwrap").unlink()
        with self.assertRaises(RuntimeError) as error:
            LocalModel(self.model)
        self.assertNotIn(self.base.name, str(error.exception))
        self.assertEqual(len(os.listdir("/proc/self/fd")), count)

    def test_reject_invalid_prompt_before_start(self):
        runner = self.open()
        for text in (b"", b"  ", b"a\n", b"c\rd", b"\t", b"a|b", b"a\\b", b"\x00", b"\x7f",
                     b"\xff", b"x" * 97, "pause", None):
            with self.subTest(text=text), self.assertRaises(ValueError):
                runner.start(text)
        self.assertFalse(hasattr(self, "child"))
        runner.start(b"x" * 96)
        self.assertEqual(self.result(runner), "pause")

    def test_pinned_model_private_prompt_and_minimal_mounts(self):
        (self.base / "libggml-vulkan.so").touch()
        (self.base / "libggml-rpc.so").touch()
        runner = self.open()
        self.model.rename(self.base / "renamed")
        self.model.write_bytes(_HEADER + b"replacement")
        runner.start(b"private CANARY")
        self.assertEqual(self.result(runner), "pause")
        self.assertEqual(os.pread(self.fd, 8, 24), b"original")
        self.assertEqual(fcntl.fcntl(self.fd, fcntl.F_GETFL) & os.O_ACCMODE, os.O_RDONLY)
        self.assertFalse(os.get_inheritable(self.fd))
        self.assertIn(b"private CANARY", self.prompt)
        self.assertNotIn("CANARY", repr(self.args))
        self.assertNotIn(self.model.name, repr(self.args))
        self.assertEqual(self.options["env"], {})
        for stream in ("stdin", "stderr"):
            self.assertEqual(self.options[stream], subprocess.DEVNULL)
        for flag in ("--unshare-all", "--die-with-parent", "--offline", "--grammar"):
            self.assertIn(flag, self.args)
        for flag in ("--share-net", "--bind", "--dev-bind", "--proc", "--dev"):
            self.assertNotIn(flag, self.args)
        for index, flag in enumerate(self.args):
            if flag == "--ro-bind":
                source = Path(self.args[index + 1])
                self.assertTrue(source.is_file())
                self.assertNotRegex(source.name, r"vulkan|rpc")
        self.assertEqual(self.args[self.args.index("-f") + 1], "/prompt")
        self.assertEqual(self.args[self.args.index("--device") + 1], "none")
        runner.close()
        runner.close()
        with self.assertRaises(OSError):
            os.fstat(self.fd)
        with self.assertRaises(RuntimeError):
            runner.start(b"pause")

    def test_only_one_complete_label_from_a_successful_child(self):
        runner = self.open()
        for label in ("pause", "resume", "status", "shutdown", "reject"):
            self.script = f"print({label!r})"
            runner.start(b"request")
            self.assertEqual(self.result(runner), label)
        for script in ("pass", "print('PAUSE')", "print('pause resume')", "print('1 allow')",
                       "print('status'); raise SystemExit(1)", "print(' ' * 100000 + 'pause')",
                       "import os; os.write(1, b'pause\\x00')"):
            with self.subTest(script=script):
                self.script = script
                runner.start(b"request")
                self.assertEqual(self.result(runner), "error")

    def test_path_lookup_and_failed_start_release_prompt_handles(self):
        del os.environ["FISSION_LLAMA"]
        runner = self.open()
        count = len(os.listdir("/proc/self/fd"))
        with patch("local_model.subprocess.Popen", side_effect=OSError("private error")):
            with self.assertRaises(RuntimeError) as error:
                runner.start(b"private request")
        self.assertNotIn("private", str(error.exception))
        self.assertEqual(len(os.listdir("/proc/self/fd")), count)
        runner.start(b"retry")
        self.assertEqual(self.result(runner), "pause")

    def test_cancel_timeout_and_restart(self):
        runner = self.open()
        self.script = "import time; time.sleep(30)"
        runner.start(b"request")
        self.assertIsNone(runner.poll())
        self.assertEqual(os.getpgid(self.child.pid), self.child.pid)
        with self.assertRaises(RuntimeError):
            runner.start(b"another request")
        runner.cancel()
        runner.cancel()
        self.assertTrue(self.child.stdout.closed)
        self.assertEqual(self.child.returncode, -signal.SIGKILL)
        self.assertIsNone(runner.poll())
        with patch("local_model._TIMEOUT", 0):
            runner.start(b"request")
            self.assertEqual(self.result(runner), "error")
        self.assertEqual(self.child.returncode, -signal.SIGKILL)
        self.script = "print('resume')"
        runner.start(b"request")
        self.assertEqual(self.result(runner), "resume")
