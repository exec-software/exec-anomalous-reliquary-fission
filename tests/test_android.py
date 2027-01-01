# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Android discovery, confinement and proof of boot, without an installed SDK."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import android


IMAGE = "android-36/google_apis/x86_64"


class AndroidTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.sdk = self.home / "Android/Sdk"
        self.image = self.install(IMAGE)
        for folder, tool in (("emulator", "emulator"), ("platform-tools", "adb")):
            path = self.sdk / folder / tool
            path.parent.mkdir()
            path.write_bytes(b"fixture")
            path.chmod(0o700)

    def install(self, image):
        api, tag, arch = image.split("/")
        folder = self.sdk / "system-images" / image
        folder.mkdir(parents=True)
        for filename in ("system.img", "vendor.img", "ramdisk.img", "kernel-ranchu"):
            (folder / filename).write_bytes(b"fixture")
        (folder / "source.properties").write_text(
            f"AndroidVersion.ApiLevel={api[8:]}\nSystemImage.TagId={tag}\nSystemImage.Abi={arch}\n")
        return folder

    def test_discovery_reads_only_supported_sdk_images_in_stable_order(self):
        self.install("android-35/google_apis_playstore/x86_64")
        self.install("android-36/default/x86_64")
        self.install("android-36/google_apis/arm64-v8a")
        self.install("android-36/unknown/x86_64")
        expected = ("android-35/google_apis_playstore/x86_64", "android-36/default/x86_64", IMAGE)
        with patch.dict(os.environ, {"HOME": str(self.home)}, clear=True), patch("android.subprocess.Popen") as run:
            self.assertEqual(android.images(), expected)
            os.environ["ANDROID_HOME"] = str(self.home / "other")
            self.assertEqual(android.images(), ())
            self.assertEqual(android.images(str(self.sdk)), expected)
            os.environ["ANDROID_HOME"] = str(self.sdk)
            os.environ["HOME"] = str(self.home / "other")
            self.assertEqual(android.images(), expected)
            self.assertFalse((self.home / "other").exists())
            self.assertFalse((self.home / ".android").exists())
            run.assert_not_called()

    def test_partial_mismatched_and_ambiguous_images_are_omitted_and_refused(self):
        metadata = self.image / "source.properties"
        valid = metadata.read_bytes()
        with patch("android.subprocess.Popen") as run:
            for raw in (b"", valid + b"SystemImage.TagId=google_apis\n", valid + b"x" * 65536,
                        valid.replace(b"36", b"35"), valid.replace(b"x86_64", b"x86"),
                        valid.replace(b"google_apis", b"default"), b"\xff"):
                metadata.write_bytes(raw)
                self.assertEqual(android.images(self.sdk), ())
                with self.assertRaises(ValueError):
                    android.launch(IMAGE, sdk=self.sdk, verify=True)
            metadata.write_bytes(valid)
            (self.image / "system.img").unlink()
            self.assertEqual(android.images(self.sdk), ())
            with self.assertRaises(OSError):
                android.launch(IMAGE, sdk=self.sdk, verify=True)
            run.assert_not_called()

    def test_refuse_links_and_non_regular_sdk_files(self):
        target = self.image / "vendor.img"
        target.unlink()
        os.mkfifo(target)
        self.assertEqual(android.images(self.sdk), ())
        target.unlink()
        target.symlink_to("system.img")
        self.assertEqual(android.images(self.sdk), ())
        target.unlink()
        target.write_bytes(b"fixture")
        for folder in (self.image, self.image.parent, self.image.parents[1], self.image.parents[2]):
            moved = folder.with_name("moved")
            folder.rename(moved)
            folder.symlink_to(moved)
            self.assertEqual(android.images(self.sdk), ())
            with self.assertRaises(OSError):
                android.launch(IMAGE, sdk=self.sdk, verify=True)
            folder.unlink()
            moved.rename(folder)

    def test_untrusted_ids_and_bad_limits_never_reach_a_process(self):
        with patch("android.subprocess.Popen") as run:
            for image in ("../" + IMAGE, "/" + IMAGE, IMAGE + "/", IMAGE + "\n",
                          "android-36/../x86_64", IMAGE + " -wipe-data", "Personal", "-avd"):
                with self.assertRaises(ValueError):
                    android.launch(image, sdk=self.sdk, verify=True)
            for limit in (0, -1, 601, True, 2.5):
                with self.assertRaises(ValueError):
                    android.launch(IMAGE, sdk=self.sdk, timeout=limit)
            run.assert_not_called()

    def test_isolated_command_has_only_pinned_sdk_mounts_and_fixed_private_guest(self):
        process = Mock(returncode=0)
        process.poll.return_value = 0
        sources = {}

        def spawn(command, **options):
            self.assertEqual(command[0], "/usr/bin/bwrap")
            self.assertEqual(options["env"], {"PATH": os.defpath})
            self.assertEqual(options["stdin"], subprocess.DEVNULL)
            for option in ("--unshare-all", "--clearenv", "--die-with-parent", "-no-metrics",
                           "-no-snapshot", "-no-window", "-no-audio", "-no-boot-anim"):
                self.assertIn(option, command)
            self.assertNotIn("DISPLAY", command)
            self.assertNotIn(str(self.home), " ".join(command))
            self.assertNotIn("ADB_SERVER_SOCKET", command)
            self.assertEqual(command[command.index("-avd") + 1], "Fission")
            self.assertEqual(command[command.index("-port") + 1], "5554")
            self.assertEqual(command[command.index("-gpu") + 1], "software")
            self.assertEqual(command[command.index("--size") + 1], str(8 << 30))
            for index, flag in enumerate(command):
                if flag not in ("--file", "--ro-bind-fd"):
                    continue
                fd, destination = int(command[index + 1]), command[index + 2]
                self.assertIn(fd, options["pass_fds"])
                if flag == "--file":
                    sources[destination] = os.pread(fd, 4096, 0)
                else:
                    self.assertTrue(os.path.samefile(fd, self.sdk / destination.removeprefix("/sdk/")))
                    sources[destination] = fd
            return process

        with patch.dict(os.environ, {"ADB_SERVER_SOCKET": "inherited", "DISPLAY": ":10"}), \
                patch("android.os.access", return_value=True), patch("android.subprocess.Popen", side_effect=spawn):
            android.launch(IMAGE, sdk=self.sdk, verify=True, timeout=45)
        process.wait.assert_called_once_with(timeout=45)
        base = "/home/.android/avd/Fission"
        self.assertEqual(set(sources), {base + ".ini", base + ".avd/config.ini",
                                        "/sdk/emulator", "/sdk/platform-tools", "/sdk/system-images/" + IMAGE})
        self.assertIn(b"target=android-36\n", sources[base + ".ini"])
        self.assertIn(f"image.sysdir.1=system-images/{IMAGE}/\n".encode(), sources[base + ".avd/config.ini"])
        for fd in (value for value in sources.values() if isinstance(value, int)):
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_boot_timeout_stops_and_reaps_namespace(self):
        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("guest", 3),
                                    subprocess.TimeoutExpired("guest", 2), -9]
        with patch("android.os.access", return_value=True), patch("android.subprocess.Popen", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "Timed out"):
                android.launch(IMAGE, sdk=self.sdk, verify=True, timeout=3)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        self.assertEqual(process.wait.call_count, 3)

    def test_no_fallback_when_isolation_or_kvm_is_unavailable(self):
        with patch("android.os.access", side_effect=[True, True, False]), patch("android.subprocess.Popen") as run:
            with self.assertRaisesRegex(RuntimeError, "kvm"):
                android.launch(IMAGE, sdk=self.sdk, verify=True)
            run.assert_not_called()
        process = Mock(returncode=1)
        process.poll.return_value = 1
        with patch("android.os.access", return_value=True), patch("android.subprocess.Popen", return_value=process) as run:
            with self.assertRaisesRegex(RuntimeError, "bubblewrap"):
                android.launch(IMAGE, sdk=self.sdk, verify=True)
            run.assert_called_once()

    def test_window_gets_only_a_new_display_cookie_and_terminates_with_the_server(self):
        server, process = Mock(), Mock()
        server.poll.side_effect = [None, 0, 0]
        process.poll.return_value = None
        authorities = []

        def spawn(command, **options):
            if command[0] == "/usr/bin/Xephyr":
                self.assertIn("-no-host-grab", command)
                self.assertIn("-nolisten", command)
                self.assertEqual(options["env"]["DISPLAY"], ":3")
                authority = Path(command[command.index("-auth") + 1])
                self.assertIn(b"MIT-MAGIC-COOKIE-1", authority.read_bytes())
                authorities.append(authority)
                os.write(options["pass_fds"][0], b"91\n")
                return server
            self.assertEqual(command[0], "/usr/bin/bwrap")
            self.assertIn("/tmp/.X11-unix/X91", command)
            self.assertIn(str(authorities[0]), command)
            self.assertIn(":91", command)
            for value in (":3", "host-auth", "-no-window", android._VERIFY):
                self.assertNotIn(value, command)
            return process

        with patch.dict(os.environ, {"DISPLAY": ":3", "XAUTHORITY": "host-auth"}), \
                patch("android.os.access", return_value=True), patch("android.subprocess.Popen", side_effect=spawn):
            android.launch(IMAGE, sdk=self.sdk)
        process.terminate.assert_called_once()
        self.assertFalse(authorities[0].exists())

    def test_no_window_instead_of_exposing_a_remote_or_missing_display(self):
        with patch("android.os.access", return_value=True), patch("android.subprocess.Popen") as run:
            for display in ("", "remote:0", "localhost:10"):
                with patch.dict(os.environ, {"DISPLAY": display}), self.assertRaisesRegex(RuntimeError, "local X11"):
                    android.launch(IMAGE, sdk=self.sdk)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
