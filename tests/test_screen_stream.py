# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise the private QEMU display protocol without a listening socket."""

from pathlib import Path
import socket
import struct
import sys
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from screen_stream import ScreenStream


VERSION = b"RFB 003.008\n"
RED = b"\xff\x00\x00\x08"
BLUE = b"\x00\x00\xff\x00"


def greeting(width=2, height=1, length=4):
    return VERSION + b"\x01\x01" + bytes(4) + struct.pack("!HH16xI", width, height, length) + b"QEMU"


def rectangle(x, y, width, height, data=b"", encoding=0):
    return struct.pack("!HHHHi", x, y, width, height, encoding) + data


def update(*rectangles):
    return struct.pack("!BxH", 0, len(rectangles)) + b"".join(rectangles)


def resize(width, height):
    return update(rectangle(0, 0, width, height, encoding=-223))


class Channel(socket.socket):
    """Send a response only after its request. Force short reads on every field."""

    def sendall(self, data):
        super().sendall(data)
        if data[0] == 3 and self.replies:
            self.peer.sendall(self.replies.pop(0))

    def recv_into(self, target):
        return super().recv_into(target, min(3, len(target)))


class ScreenStreamTests(unittest.TestCase):
    def pair(self, *replies, hello=greeting()):
        client, peer = socket.socketpair()
        self.addCleanup(peer.close)
        peer.settimeout(1)
        channel = Channel(fileno=client.detach())
        self.addCleanup(channel.close)
        channel.replies = list(replies)
        channel.peer = peer
        peer.sendall(hello)
        return ScreenStream(channel), channel, peer

    def check_png(self, data, width, height, scanlines):
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        offset = 8
        for expected in (b"IHDR", b"IDAT", b"IEND"):
            length, kind = struct.unpack_from("!I4s", data, offset)
            self.assertEqual(kind, expected)
            payload = data[offset + 8:offset + 8 + length]
            crc, = struct.unpack_from("!I", data, offset + 8 + length)
            self.assertEqual(crc, zlib.crc32(kind + payload))
            if kind == b"IHDR":
                self.assertEqual(struct.unpack("!IIBBBBB", payload), (width, height, 8, 6, 0, 0, 0))
            if kind == b"IDAT":
                self.assertEqual(zlib.decompress(payload), scanlines)
            offset += 12 + length
        self.assertEqual(offset, len(data))

    def test_exact_view_only_exchange_and_fresh_pixels(self):
        stream, channel, peer = self.pair(update(rectangle(0, 0, 2, 1, RED + BLUE)),
                                          update(rectangle(0, 0, 2, 1, BLUE + RED)))
        peer.setblocking(False)
        with self.assertRaises(BlockingIOError):
            peer.recv(1)
        self.check_png(stream.frame(), 2, 1, b"\0\xff\0\0\xff\0\0\xff\xff")
        self.check_png(stream.frame(), 2, 1, b"\0\0\0\xff\xff\xff\0\0\xff")
        stream.close()
        stream.close()
        self.assertEqual(channel.fileno(), -1)
        pixel_format = struct.pack("!B3xBBBBHHHBBB3x", 0, 32, 24, 0, 1, 255, 255, 255, 0, 8, 16)
        encodings = struct.pack("!BxHii", 2, 2, 0, -223)
        request = struct.pack("!BBHHHH", 3, 0, 0, 0, 2, 1)
        self.assertEqual(peer.recv(4096), VERSION + b"\x01\x01" + pixel_format + encodings + request * 2)

    def test_disjoint_rectangles_may_arrive_out_of_order(self):
        stream, _, _ = self.pair(update(rectangle(1, 0, 1, 2, BLUE + RED),
                                        rectangle(0, 0, 1, 2, RED + BLUE)), hello=greeting(2, 2))
        self.check_png(stream.frame(), 2, 2, b"\0\xff\0\0\xff\0\0\xff\xff\0\0\0\xff\xff\xff\0\0\xff")

    def test_resize_before_and_during_frame_never_issues_an_extra_request(self):
        stream, _, peer = self.pair(resize(1, 2) + update(rectangle(0, 0, 1, 2, RED + BLUE)),
                                    update(rectangle(0, 0, 1, 1, BLUE)))
        self.check_png(stream.frame(), 1, 2, b"\0\xff\0\0\xff\0\0\0\xff\xff")
        peer.sendall(resize(3, 1) + resize(1, 1))
        self.check_png(stream.frame(), 1, 1, b"\0\0\0\xff\xff")
        wire = peer.recv(4096)
        self.assertEqual(wire[46:], struct.pack("!BBHHHH", 3, 0, 0, 0, 2, 1)
                         + struct.pack("!BBHHHH", 3, 0, 0, 0, 1, 1))

    def test_unsolicited_data_cannot_satisfy_the_next_request(self):
        fresh = update(rectangle(0, 0, 2, 1, BLUE + RED))
        stream, channel, peer = self.pair(fresh + fresh)
        stream.frame()
        peer.recv(4096)
        with self.assertRaisesRegex(ValueError, "Unsolicited"):
            stream.frame()
        self.assertEqual(channel.fileno(), -1)

    def test_handshake_cannot_preload_the_first_frame(self):
        stale = update(rectangle(0, 0, 2, 1, RED + BLUE))
        stream, channel, _ = self.pair(hello=greeting() + resize(2, 1) + stale)
        with self.assertRaisesRegex(ValueError, "Unsolicited"):
            stream.frame()
        self.assertEqual(channel.fileno(), -1)

    def test_excessive_or_invalid_deadlines_do_not_extend_the_budget(self):
        for timeout in (True, 0, 1.01, float("nan"), float("inf")):
            with self.subTest(timeout=timeout):
                stream, channel, _ = self.pair()
                with self.assertRaisesRegex(ValueError, "deadline"):
                    stream.frame(timeout=timeout)
                self.assertEqual(channel.fileno(), -1)

    def test_bad_negotiation_and_unbounded_initial_fields(self):
        for hello in (b"RFB 003.007\n", VERSION + b"\x02\x01", VERSION + b"\x01\x02",
                      VERSION + b"\x01\x01" + struct.pack("!I", 1), greeting(length=4097),
                      greeting(0, 1), greeting(1, 8193), greeting(4097, 4096)):
            with self.subTest(hello=hello):
                stream, channel, _ = self.pair(hello=hello)
                with self.assertRaises(ValueError):
                    stream.frame()
                self.assertEqual(channel.fileno(), -1)

    def test_unknown_messages_unsupported_encodings_gaps_overlap_and_resize_limits(self):
        left = rectangle(0, 0, 1, 1, RED)
        for reply in (b"\x03\0\0\0", update(), struct.pack("!BxH", 0, 4097),
                      update(rectangle(0, 0, 2, 1, encoding=1)), update(rectangle(1, 0, 2, 1)),
                      update(rectangle(0, 0, 1, 0)), update(left), update(left, left),
                      update(left, rectangle(0, 0, 1, 1, encoding=-223)),
                      resize(8193, 1), resize(4096, 4097), resize(1, 1) * 4):
            with self.subTest(reply=reply):
                stream, channel, _ = self.pair(reply)
                with self.assertRaises(ValueError):
                    stream.frame()
                self.assertEqual(channel.fileno(), -1)

    def test_truncated_and_stalled_streams_retire_the_channel(self):
        stream, channel, peer = self.pair(hello=VERSION[:7])
        peer.shutdown(socket.SHUT_WR)
        with self.assertRaisesRegex(OSError, "closed"):
            stream.frame()
        self.assertEqual(channel.fileno(), -1)
        stream, channel, _ = self.pair(update(rectangle(0, 0, 2, 1, RED)))
        with self.assertRaises(TimeoutError):
            stream.frame(timeout=0.05)
        self.assertEqual(channel.fileno(), -1)

    def test_fragments_share_one_deadline(self):
        stream, channel, _ = self.pair(update(rectangle(0, 0, 2, 1, RED + BLUE)))
        with patch("screen_stream.time.monotonic", side_effect=(i * 0.1 for i in range(50))):
            with self.assertRaises(TimeoutError):
                stream.frame()
        self.assertEqual(channel.fileno(), -1)

    def test_png_budget_counts_container_bytes_too(self):
        stream, channel, _ = self.pair(update(rectangle(0, 0, 2, 1, RED + BLUE)))
        with patch("screen_stream._MAX_PNG", 60), self.assertRaisesRegex(ValueError, "size limit"):
            stream.frame()
        self.assertEqual(channel.fileno(), -1)
