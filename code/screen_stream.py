# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Pull a complete view-only frame from QEMU over a private connected socket."""

import select
import struct
import time
import zlib


_VERSION = b"RFB 003.008\n"
# SetPixelFormat requests little-endian RGBX, with the red channel in the low byte.
_FORMAT = struct.pack("!B3xBBBBHHHBBB3x", 0, 32, 24, 0, 1, 255, 255, 255, 0, 8, 16)
_DESKTOP_SIZE = -223
_ENCODINGS = struct.pack("!BxHii", 2, 2, 0, _DESKTOP_SIZE)
_MAX_PNG = 16 * 1024 * 1024


def _geometry(width, height):
    if not (0 < width <= 8192 and 0 < height <= 8192 and width * height <= 4096 * 4096):
        raise ValueError("Invalid screen dimensions.")
    return width, height


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("Screen frame timed out.")
    return left


def _chunk(kind, payload):
    crc = zlib.crc32(payload, zlib.crc32(kind))
    return struct.pack("!I4s", len(payload), kind) + payload + struct.pack("!I", crc)


def _png(width, height, pixels, deadline):
    # Encode unfiltered RGBA rows without allocating a second full-size image.
    header = struct.pack("!IIBBBBB", width, height, 8, 6, 0, 0, 0)
    stride = width * 4
    row = bytearray(stride + 1)
    opaque = b"\xff" * width
    encoder = zlib.compressobj(level=1)
    data = bytearray()
    for start in range(0, len(pixels), stride):
        _remaining(deadline)
        row[1:] = pixels[start:start + stride]
        row[4::4] = opaque
        data.extend(encoder.compress(row))
        if len(data) > _MAX_PNG:
            raise ValueError("Screen frame exceeds the preview size limit.")
    data.extend(encoder.flush())
    # Signature, IHDR, IDAT and IEND add 57 bytes.
    if len(data) + 57 > _MAX_PNG:
        raise ValueError("Screen frame exceeds the preview size limit.")
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", data) + _chunk(b"IEND", b"")


class ScreenStream:
    """Own one socketpair endpoint. Only the host requests framebuffer updates."""

    def __init__(self, channel):
        self._channel = channel
        self._size = None

    def close(self):
        self._channel.close()

    def _send(self, message, deadline):
        self._channel.settimeout(_remaining(deadline))
        self._channel.sendall(message)

    def _fill(self, target, deadline):
        while target:
            self._channel.settimeout(_remaining(deadline))
            count = self._channel.recv_into(target)
            if not count:
                raise OSError("QEMU closed the screen stream.")
            target = target[count:]

    def _read(self, size, deadline):
        data = bytearray(size)
        self._fill(memoryview(data), deadline)
        return data

    def _start(self, deadline):
        if self._read(12, deadline) != _VERSION:
            raise ValueError("Expected RFB 3.8 from QEMU.")
        self._send(_VERSION, deadline)
        # Only the single mode supplied by the host's private QEMU pair.
        if self._read(2, deadline) != b"\x01\x01":
            raise ValueError("Unexpected screen handshake.")
        self._send(b"\x01", deadline)
        if self._read(4, deadline) != bytes(4):
            raise ValueError("QEMU refused the screen stream.")
        self._send(b"\x01", deadline)  # Shared ClientInit, never displace a viewer.
        width, height, length = struct.unpack("!HH16xI", self._read(24, deadline))
        self._size = _geometry(width, height)
        if length > 4096:
            raise ValueError("Screen name is too long.")
        self._read(length, deadline)
        self._send(_FORMAT + _ENCODINGS, deadline)

    def _update(self, deadline, *, resize_only=False):
        width, height = self._size
        kind, count = struct.unpack("!BxH", self._read(4, deadline))
        if kind != 0 or not 1 <= count <= 4096:
            raise ValueError("Expected a bounded framebuffer update.")
        pixels = None
        covered = [0] * height
        remaining = width * height
        for _ in range(count):
            x, y, w, h, encoding = struct.unpack("!HHHHi", self._read(12, deadline))
            if encoding == _DESKTOP_SIZE and count == 1 and x == 0 and y == 0:
                self._size = _geometry(w, h)
                return None
            if resize_only:
                raise ValueError("Unsolicited screen pixels.")
            if encoding != 0 or not w or not h or x + w > width or y + h > height:
                raise ValueError("Invalid screen rectangle.")
            if pixels is None:
                pixels = memoryview(bytearray(width * height * 4))
            # A byte count alone cannot distinguish repeated pixels from complete coverage.
            mask = ((1 << w) - 1) << x
            for line in range(y, y + h):
                if covered[line] & mask:
                    raise ValueError("Overlapping screen rectangles.")
                covered[line] |= mask
            remaining -= w * h
            if w == width:
                self._fill(pixels[y * width * 4:(y + h) * width * 4], deadline)
            else:
                for line in range(y, y + h):
                    start = (line * width + x) * 4
                    self._fill(pixels[start:start + w * 4], deadline)
        if remaining:
            raise ValueError("Incomplete screen frame.")
        return _png(width, height, pixels, deadline)

    def frame(self, *, timeout=1.0):
        """Request one new image. A failed exchange retires the entire stream."""
        try:
            if type(timeout) not in (float, int) or not 0 < timeout <= 1:
                raise ValueError("Invalid screen deadline.")
            deadline = time.monotonic() + timeout
            if self._size is None:
                self._start(deadline)
            # Mode changes can also arrive between requests. Only a
            # stand-alone resize may be waiting before the next request.
            poller = select.poll()
            poller.register(self._channel, select.POLLIN)
            for _ in range(4):
                if not poller.poll(0):
                    break
                self._update(deadline, resize_only=True)
            else:
                raise ValueError("Guest screen size kept changing.")
            self._send(struct.pack("!BBHHHH", 3, 0, 0, 0, *self._size), deadline)
            # QEMU can send a stand-alone DesktopSize followed by a full raw
            # update for this same request. A second request would queue a
            # stale reply for the next viewer acknowledgement.
            for _ in range(4):
                frame = self._update(deadline)
                if frame is not None:
                    _remaining(deadline)
                    return frame
            raise ValueError("Guest screen size kept changing.")
        except (OSError, ValueError):
            self.close()
            raise
