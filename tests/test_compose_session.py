# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Read real BIOS key pairs and their composed glyphs from a disposable guest."""

from importlib.util import find_spec
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from media import open_media
from provider import Refused, launch


class ComposeSessionTests(unittest.TestCase):
    @unittest.skipUnless(all(shutil.which(x) for x in ("as", "ld", "qemu-system-x86_64")),
                         "Needs QEMU and GNU binutils")
    @unittest.skipUnless(find_spec("PIL"), "Needs Pillow for the guest display")
    def test_international_dead_keys_reach_the_guest(self):
        accelerators = ("tcg", "kvm") if os.environ.get("FISSION_TEST_KVM") == "1" else ("tcg",)
        for accelerator in accelerators:
            with self.subTest(accelerator=accelerator):
                self.exercise(accelerator)

    def exercise(self, accelerator):
        from PIL import Image
        from typing_smoke import keystrokes

        def planner(verb, before, action):
            self.assertEqual(verb, "transition")
            return {"expected": {("prelaunch", "start"): "running",
                                 ("running", "screen"): "running",
                                 ("running", "guest-type"): "running",
                                 ("running", "shutdown"): "stopped"}[before, action]}

        def wait_for_keys(expected):
            # Poll only the frame. Resending input on a late frame would mask a lost key.
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                guest.act("screen", png)
                with Image.open(png) as image:
                    frame = image.convert("RGB")
                png.unlink()
                actual = keystrokes(frame)
                if actual == list(expected):
                    return frame
                time.sleep(0.03)
            self.fail(f"Expected BIOS bytes {list(expected)}, saw {actual}")

        def glyphs(frame, row):
            # 40 columns by 25 rows, with an eleven-character sample at column 22.
            w, h = frame.size
            return frame.crop((22 * w // 40, row * h // 25, 33 * w // 40, (row + 1) * h // 25))

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            obj, disk, png = base / "boot.o", base / "guest.img", base / "view.png"
            subprocess.run(["as", "--32", ROOT / "tests/compose_guest.s", "-o", obj], check=True)
            subprocess.run(["ld", "-m", "elf_i386", "-Ttext", "0x7c00", "--oformat", "binary",
                            "-o", disk, obj], check=True)
            self.assertEqual(disk.stat().st_size, 512)
            with disk.open("ab") as stream:
                stream.truncate(1024**2)
            plan = dict(profile="anomalous", memory_mib=64, cpus=1, accelerator=accelerator)
            with open_media(disk) as source, launch(shutil.which("qemu-system-x86_64"), source,
                                                   plan, planner) as guest:
                guest.act("start")
                ready = wait_for_keys(b"")
                target = glyphs(ready, 18)
                self.assertIsNotNone(target.getbbox())
                self.assertIsNone(glyphs(ready, 9).getbbox())

                # A refused character must leave neither half of the pair in the log.
                with self.assertRaises(Refused):
                    guest.type_composed(ord("é"), guard=lambda _: False)
                sample = "éñüêàÉÑÜ'\"^"
                expected = b"'e~n\"u^e`a'E~N\"U' \" ^ "
                self.assertEqual(len(expected), 2 * len(sample))
                for index, character in enumerate(sample, 1):
                    guard = Mock(return_value=True)
                    guest.type_composed(ord(character), guard=guard)
                    guard.assert_called_once_with("running")
                    # QMP acknowledges a request before the BIOS necessarily
                    # reads it. Check each pair in the guest without resending.
                    final = wait_for_keys(expected[:2 * index])
                self.assertEqual(glyphs(final, 9).tobytes(), target.tobytes())
                guest.act("shutdown")
