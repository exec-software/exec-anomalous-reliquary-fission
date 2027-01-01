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

    def test_require_every_content_seal_and_allow_additional_kernel_seals(self):
        with android.prepare_apk(self.file) as apk:
            with patch("android.fcntl.fcntl", return_value=android._SEALS | 0x20), apk.reader() as reader:
                self.assertEqual(reader.read(), self.content)
            with patch("android.fcntl.fcntl", return_value=android._SEALS & ~android.fcntl.F_SEAL_WRITE), \
                    self.assertRaises(ValueError):
                apk.reader()

    def test_mutating_source_cannot_change_the_snapshot_during_copy(self):
        digest = hashlib.sha256()
        def update(block):
            digest.update(block)
            self.file.write_bytes(b"changed")
        with patch("android.hashlib.sha256") as factory:
            factory.return_value.update.side_effect = update
            with self.assertRaisesRegex(ValueError, "changed"), android.prepare_apk(self.file):
                self.fail("source changed")


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        import android_device
        self.device = android_device
        self.name = "org.anomalous.fission.demo"
        self.digest = "a" * 64
        self.before = "package:android\npackage:com.android.settings"
        self.after = self.before + "\npackage:" + self.name
        self.path = "/data/app/~~folder-XYZ==/" + self.name + "-abc_1==/base.apk"
        self.answers = [self.before, "Performing Streamed Install\nSuccess", self.after,
                        "package:" + self.path, self.digest + "  " + self.path]

    def test_one_new_package_verified_against_the_accepted_bytes(self):
        with patch.object(self.device, "_output", side_effect=self.answers) as run:
            self.assertEqual(self.device.install(self.digest), self.name)
        self.assertEqual(run.call_args_list[1].args,
                         ("install", "--no-incremental", "--streaming", "/run/application.apk"))
        self.assertEqual(run.call_args_list[-1].args, ("shell", "sha256sum", self.path))

    def test_refuse_ambiguous_or_unverified_packages(self):
        for field, replacement in (
                (0, ""), (1, "Failure"), (2, self.before), (2, self.after + "\npackage:org.other"),
                (2, self.after + ";extra"), (3, "package:/system/app/file.apk"),
                (3, "package:" + self.path + "\npackage:/split.apk"),
                (3, "package:/data/app/../base.apk"), (3, "package:/data/app/name $var/base.apk"),
                (4, "0" * 64 + "  " + self.path), (4, self.digest + "  /unrelated")):
            answers = self.answers.copy()
            answers[field] = replacement
            with self.subTest(field=field, replacement=replacement), \
                    patch.object(self.device, "_output", side_effect=answers) as run, \
                    self.assertRaises(self.device.Refusal):
                self.device.install(self.digest)
            self.assertEqual(run.call_count, field + 1)

    def test_worker_rejects_nonzero_adb_results_and_uses_only_private_serial(self):
        import subprocess
        with patch.object(self.device.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 1, b"Success", b"")) as execute, self.assertRaises(self.device.Refusal):
            self.device._output("install", "/run/application.apk")
        self.assertEqual(execute.call_args.args[0][:3], ["/sdk/platform-tools/adb", "-s", "emulator-5554"])

    def test_resolve_launcher_without_requiring_a_default_intent_filter(self):
        component = self.name + "/.MainActivity"
        with patch.object(self.device, "_output", side_effect=[
                "priority=0 isDefault=false\n" + component,
                "Status: ok\nLaunchState: COLD\nActivity: " + component + "\nComplete"]) as call:
            self.device.start(self.name)
        resolve, start = (c.args for c in call.call_args_list)
        self.assertEqual(resolve[:5], ("shell", "cmd", "package", "resolve-activity", "--brief"))
        self.assertEqual(resolve[-2:], ("-p", self.name))
        self.assertEqual(start[-2:], ("-n", component))
        self.assertIn("-W", start)

    def test_never_start_an_external_or_malformed_component(self):
        for reply in ("", "No activity found", "android/.ResolverActivity", self.name + "/.Main;extra",
                      self.name + "/.Class$2", self.name + "/../Main", self.name + "/.Main\nother"):
            with patch.object(self.device, "_output", return_value=reply) as ask, self.assertRaises(self.device.Refusal):
                self.device.start(self.name)
            ask.assert_called_once()
        with patch.object(self.device, "_output") as ask, self.assertRaises(self.device.Refusal):
            self.device.start("org.invalid;other")
        ask.assert_not_called()

    def test_positive_launch_requires_status_and_exact_package(self):
        component = self.name + "/.MainActivity"
        for output in ("Status: ok", "Status: timeout\nActivity: " + component,
                       "Status: ok\nActivity: " + self.name + ".other/.Main",
                       "Status: ok\nActivity: " + component + "\nError: failed",
                       "Status: ok\nActivity: " + component + "\nActivity: unexpected"):
            with patch.object(self.device, "_output", side_effect=[component, output]), \
                    self.assertRaises(self.device.Refusal):
                self.device.start(self.name)

    def test_worker_rejects_invalid_snapshot_before_boot(self):
        with tempfile.TemporaryDirectory() as root:
            changed = Path(root) / "Application.apk"
            changed.write_bytes(b"changed")
            with patch.object(self.device, "_APK", changed), patch.object(self.device.subprocess, "run") as execute:
                self.assertEqual(self.device.main("verify", 5, self.digest, []), 40)
                execute.assert_not_called()

    def test_worker_report_is_a_single_bounded_package_id(self):
        from io import BytesIO
        self.assertEqual(android._result(BytesIO((self.name + "\n").encode())), self.name)
        for report in (b"", b"android\n", b"x.y", b"a.b;z\n", b"app.one\napp.two\n",
                       b"another.path/this\n", b"a." + b"b" * 254 + b"\n"):
            with self.assertRaises(RuntimeError):
                android._result(BytesIO(report))


class AndroidLauncherTests(unittest.TestCase):
    def test_closing_outer_window_preserves_report_or_cancels_before_start(self):
        from io import BytesIO
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "demo.apk"
            path.write_bytes(b"PK\x03\x04fixture")
            for report, expected in ((b"org.example.App\n", "org.example.App"), (b"", None)):
                server = Mock()
                server.poll.return_value = 0
                process = Mock(stdout=BytesIO(report), returncode=-15)
                process.poll.return_value = None
                with android.prepare_apk(path) as apk, patch("android._sandbox", return_value=([], ())), \
                        patch("android._display", return_value=(server, [])), \
                        patch("android.subprocess.Popen", return_value=process):
                    self.assertEqual(android.launch("example", apk=apk), expected)
                process.terminate.assert_called_once()
                self.assertTrue(process.stdout.closed)
            with self.assertRaises(RuntimeError):
                android._result(BytesIO(b"unfinished"), allow_cancel=True)

    def test_namespace_receives_only_the_sealed_apk_and_fixed_worker(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from io import BytesIO
        import subprocess
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            path = root / "offline secret.apk"
            path.write_bytes(b"PK\x03\x04fixture")
            apk = stack.enter_context(android.prepare_apk(path))
            path.write_bytes(b"changed")
            def spawn(command, **options):
                self.assertNotIn(str(root), " ".join(command))
                self.assertNotIn(path.name, " ".join(command))
                self.assertEqual(options["stdout"], subprocess.PIPE)
                self.assertEqual(options["env"], {"PATH": os.defpath})
                bound = {}
                for index, word in enumerate(command):
                    if word == "--ro-bind-data":
                        fd = int(command[index + 1])
                        self.assertIn(fd, options["pass_fds"])
                        bound[command[index + 2]] = os.pread(fd, 65536, 0)
                self.assertEqual(bound["/run/application.apk"], b"PK\x03\x04fixture")
                self.assertEqual(bound["/run/deploy.py"],
                                 Path(android.__file__).with_name("android_device.py").read_bytes())
                start = command.index("/usr/bin/python3")
                self.assertEqual(command[start:start + 7], ["/usr/bin/python3", "-I", "-B", "/run/deploy.py",
                                                          "verify", "300", apk.sha256])
                proc = Mock(returncode=0, stdout=BytesIO(b"org.example.App\n"))
                proc.poll.return_value = 0
                return proc
            stack.enter_context(patch("android._sandbox", return_value=(["/usr/bin/bwrap"], ())))
            stack.enter_context(patch("android.subprocess.Popen", side_effect=spawn))
            self.assertEqual(android.launch("example", verify=True, apk=apk), "org.example.App")

    def test_no_path_accepted_instead_of_prepared_apk(self):
        with patch("android._sandbox", return_value=([], ())), patch("android.subprocess.Popen") as run:
            with self.assertRaises(ValueError):
                android.launch("test", verify=True, apk="file.apk")
            run.assert_not_called()

    def test_cli_requires_explicit_confirmation_and_rejects_a_wrong_digest(self):
        import subprocess
        launcher = os.environ.get("FISSION_LAUNCHER") or Path(__file__).resolve().parents[1] / "fission"
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "private-name.apk"
            path.write_bytes(b"PK\x03\x04small")
            for args, expected in ((["--apk", path], "--disposable"),
                                   (["--disposable", "--apk-sha256", "a" * 64], "requires --apk"),
                                   (["--disposable", "--apk", path, "--apk-sha256", "a" * 64], "does not match")):
                result = subprocess.run([launcher, "--json", "android", "verify", "example", *args],
                                        capture_output=True, text=True, timeout=15,
                                        env={"PATH": os.defpath, "HOME": root})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn(path.name, result.stderr)
