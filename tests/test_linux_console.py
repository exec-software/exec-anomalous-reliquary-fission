# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise the launch contract and the clipboard peer without opening a display."""

import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from clipboard import CAPS, CHUNK, DATA, DEMAND, GRAB, HEADER, LIMIT, Peer, RELEASE, REQUEST, SELECTION, TEXT, ZERO, packets
from provider import Refused, launch
from startup import parse_setup, review_machine


class OptionsTests(unittest.TestCase):
    def test_explicit_window_required(self):
        launcher = os.environ.get("FISSION_LAUNCHER", ROOT / "fission")
        for mode in (["desk", "foo", "--stream"], ["run", "foo"]):
            for option in ("--gpu", "--relative", "--clipboard"):
                result = subprocess.run([launcher, *mode, option], capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"require --window", result.stderr)

    def test_private_channel_only_with_explicit_boolean_in_a_window(self):
        for window, value in ((False, True), (True, 1), (True, "on"), (True, None)):
            with self.assertRaisesRegex(Refused, "Clipboard"), launch(None, None, {"clipboard": value}, None, window):
                self.fail("unexpected guest")

    def test_options_round_trip_with_existing_disk_fields(self):
        source = SimpleNamespace(size=512, kind="iso", boot_modes=("bios", "uefi"))
        plan = dict(profile="iso", memory_mib=512, cpus=1, accelerator="tcg")
        for bits in ("001", "010", "011", "100", "101", "110", "111"):
            reply = f"start 512 1 tcg 1 0 create 8 remember uefi qcow2 linux-{bits}\n".encode()
            choice = parse_setup(reply, boot_modes=source.boot_modes, iso_source=True)
            self.assertEqual((choice.relative, choice.gpu, choice.clipboard), tuple(bit == "1" for bit in bits))
            with patch("startup._display", return_value=reply) as display:
                self.assertEqual(review_machine([], None, "x.iso", source, plan, False, False, choice), choice)
                self.assertEqual(display.call_args.args[2][17:], ("uefi", "both", "qcow2", "linux-" + bits))

    def test_invalid_or_misplaced_options(self):
        for suffix in ("0 0 saved 8 bios linux-001", "2 0 saved 8 bios linux-100", "1 0 saved 8 bios linux-2",
                       "1 0 saved 8 bios linux-010 linux-001", "1 0 saved 8 bios linux-11x", "1 0 archive 8 bios linux-001"):
            with self.subTest(suffix=suffix), self.assertRaises(Refused):
                parse_setup(f"start 512 1 tcg {suffix}\n".encode(), boot_modes=("bios",))
        with self.assertRaises(Refused):
            parse_setup(b"restore 512 1 tcg 1 0 snapshot 8 linux-001\n")


class ClipboardTests(unittest.TestCase):
    def setUp(self):
        self.sent, self.published = [], []
        self.peer = Peer(lambda *args: self.sent.append(args), self.published.append)

    def connect(self):
        self.peer.receive(CAPS, struct.pack("<II", 1, DEMAND | SELECTION | 1))
        self.assertEqual(self.sent.pop(), (CAPS, struct.pack("<II", 0, DEMAND | SELECTION)))

    def test_requires_clipboard_selection_negotiation_and_a_new_copy(self):
        self.peer.receive(CAPS, struct.pack("<II", 0, DEMAND))
        self.peer.copied(self.peer.changed(), b"before")
        self.peer.receive(GRAB, ZERO + TEXT)
        self.connect()
        self.peer.receive(REQUEST, ZERO + TEXT)
        self.assertEqual(self.sent, [(DATA, ZERO + ZERO)])
        self.peer.copied(self.peer.changed(), b"after")
        self.peer.receive(REQUEST, ZERO + TEXT)
        self.peer.changed()
        self.peer.receive(REQUEST, ZERO + TEXT)
        self.assertEqual(self.sent[1:], [(GRAB, ZERO + TEXT), (DATA, ZERO + TEXT + b"after"),
                                         (RELEASE, ZERO), (DATA, ZERO + ZERO)])

    def test_only_requested_plain_text_and_no_echo(self):
        self.connect()
        content = "One line\n雪".encode()
        self.peer.receive(DATA, ZERO + TEXT + content)
        for bad in (TEXT + TEXT, ZERO + b"\x02\0\0\0", ZERO + b"\x01"):
            self.peer.receive(GRAB, bad)
            self.peer.receive(REQUEST, bad)
        self.assertEqual((self.sent, self.published), ([], []))
        self.peer.receive(GRAB, ZERO + TEXT)
        self.peer.receive(DATA, ZERO + TEXT + content)
        self.peer.copied(self.peer.changed(), content)
        self.assertEqual(self.sent, [(REQUEST, ZERO + TEXT)])
        self.assertEqual(self.published, [content.decode()])

    def test_ignored_values_and_late_replies(self):
        self.connect()
        old = self.peer.changed()
        self.peer.changed()
        self.peer.copied(old, b"late")
        for payload in (b"", b"a\0b", b"\xff", b"x" * (LIMIT + 1)):
            self.peer.copied(self.peer.changed(), payload)
            self.peer.receive(GRAB, ZERO + TEXT)
            self.peer.receive(DATA, ZERO + TEXT + payload)
        self.peer.receive(GRAB, ZERO + TEXT)
        self.peer.changed()
        self.peer.receive(DATA, ZERO + TEXT + b"late")
        self.assertFalse(self.published)
        self.assertTrue(all(kind == REQUEST for kind, _ in self.sent))

    def test_fragmented_and_coalesced_agent_stream(self):
        self.connect()
        for size in (2040, 8192, LIMIT):
            data = b"a" * size
            outgoing = list(packets(DATA, ZERO + TEXT + data))
            self.assertTrue(all(len(chunk) <= 2048 + CHUNK.size for chunk in outgoing))
            message = b"".join(chunk[CHUNK.size:] for chunk in outgoing)
            for wire in (b"".join(outgoing), CHUNK.pack(1, len(message)) + message):
                wire = b"".join(packets(GRAB, ZERO + TEXT)) + wire
                for i in range(0, len(wire), 37):
                    self.peer.feed(wire[i:i+37])
                self.assertEqual(self.published.pop(), data.decode())

    def test_rapid_guest_copies_coalesce_without_replacing_a_later_host_copy(self):
        self.connect()
        for _ in range(3):
            self.peer.receive(GRAB, ZERO + TEXT)
        self.assertEqual(self.sent, [(REQUEST, ZERO + TEXT)])
        self.peer.receive(DATA, ZERO + TEXT + b"stale")
        self.assertEqual(self.sent, [(REQUEST, ZERO + TEXT)] * 2)
        self.peer.receive(DATA, ZERO + TEXT + b"newest")
        self.assertEqual(self.published, ["newest"])
        for cancel in (self.peer.changed, lambda: self.peer.receive(RELEASE, ZERO)):
            self.sent.clear()
            self.peer.receive(GRAB, ZERO + TEXT)
            self.peer.receive(GRAB, ZERO + TEXT)
            cancel()
            self.peer.receive(DATA, ZERO + TEXT + b"late")
            self.assertEqual(self.sent, [(REQUEST, ZERO + TEXT)])
            self.assertEqual(self.published, ["newest"])

    def test_invalid_headers_stop_the_bridge(self):
        for wire in (CHUNK.pack(2, 1), CHUNK.pack(1, 0), CHUNK.pack(1, LIMIT + HEADER.size + 9),
                     CHUNK.pack(1, HEADER.size) + HEADER.pack(2, DATA, 0, 0),
                     CHUNK.pack(1, HEADER.size) + HEADER.pack(1, DATA, 0, LIMIT + 9)):
            self.setUp()
            with self.assertRaises(ValueError):
                self.peer.feed(wire)
