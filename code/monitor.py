# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""One synchronous QMP conversation over a guest's private pipes or socket pair."""

from array import array
import json
import math
import os
import select
import socket
import time


_MAX_FRAME = 1024 * 1024


class MonitorError(RuntimeError):
    """The monitor failed to complete the requested exchange."""


class MonitorClosed(MonitorError):
    """The peer disconnected. Only the child exit status can confirm a clean stop."""


class CommandError(MonitorError):
    """QEMU declined a command but the reply stream is still synchronized."""


def _deadline(timeout):
    # Linux poll takes a signed 32-bit millisecond interval.
    if type(timeout) not in (int, float) or not 0 < timeout <= 2147483:
        raise MonitorError("Invalid QMP timeout")
    return time.monotonic() + timeout


def _wait(fd, event, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise MonitorError("QMP timeout")
    poller = select.poll()
    poller.register(fd, event)
    # POLLHUP and POLLERR also wake poll. The next read/write distinguishes EOF from failure.
    if not poller.poll(math.ceil(remaining * 1000)):
        raise MonitorError("QMP timeout")


def _invalid_constant(value):
    # Python's default JSON reader also accepts NaN and Infinity.
    raise ValueError(value)


class Monitor:
    """Use unbuffered binary streams. The caller retains ownership of both streams."""

    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self._buffer = bytearray()
        self._sequence = 0
        try:
            os.set_blocking(reader.fileno(), False)
            os.set_blocking(writer.fileno(), False)
        except (OSError, ValueError) as exc:
            raise MonitorError(f"Cannot configure QMP pipes: {exc}") from exc

    def handshake(self, timeout=5.0):
        deadline = _deadline(timeout)
        greeting = self._receive(deadline)
        if not isinstance(greeting.get("QMP"), dict):
            raise MonitorError("Invalid QMP greeting")
        self._execute("qmp_capabilities", None, deadline)

    def execute(self, command, arguments=None, timeout=3.0):
        return self._execute(command, arguments, _deadline(timeout))

    def connect_display(self):
        """Pass only a freshly created, connected endpoint to this QEMU."""
        if (self.reader is not self.writer or not isinstance(self.writer, socket.socket)
                or self.writer.family != socket.AF_UNIX):
            raise MonitorError("The display requires a private Unix monitor.")
        local, peer = socket.socketpair()
        try:
            deadline = _deadline(1.0)
            with peer:
                self._execute("getfd", {"fdname": "screen"}, deadline, peer=peer)
            try:
                self._execute("add_client", {"protocol": "vnc", "fdname": "screen"}, deadline)
            except CommandError:
                # QEMU may already have consumed the name before declining.
                try:
                    self._execute("closefd", {"fdname": "screen"}, deadline)
                except CommandError:
                    pass
                raise
            return local
        except BaseException:
            local.close()
            raise

    def _execute(self, command, arguments, deadline, *, peer=None):
        if not isinstance(command, str) or not command:
            raise MonitorError("Expected a QMP command name")
        if arguments is not None and not isinstance(arguments, dict):
            raise MonitorError("Expected a QMP arguments object")
        self._sequence += 1
        request = {"execute": command, "id": self._sequence}
        if arguments is not None:
            request["arguments"] = arguments
        try:
            wire = json.dumps(request, allow_nan=False, separators=(",", ":")).encode() + b"\r\n"
        except (TypeError, ValueError, RecursionError) as exc:
            raise MonitorError("Invalid QMP request") from exc
        if len(wire) > _MAX_FRAME:
            raise MonitorError("QMP request too large")
        pending = memoryview(wire)
        while pending:
            try:
                fd = self.writer.fileno()
                _wait(fd, select.POLLOUT, deadline)
                if peer is None:
                    sent = os.write(fd, pending)
                else:
                    rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", [peer.fileno()]))]
                    sent = self.writer.sendmsg([pending], rights)
                    # A short successful write already transferred the FD.
                    peer = None
            except BlockingIOError:
                continue
            except (BrokenPipeError, ConnectionResetError) as exc:
                raise MonitorClosed(f"QMP write failed: {exc}") from exc
            except (OSError, ValueError) as exc:
                raise MonitorError(f"QMP write failed: {exc}") from exc
            if not sent:
                raise MonitorClosed("Closed QMP writer")
            pending = pending[sent:]

        while True:
            response = self._receive(deadline)
            if "event" in response:
                if not isinstance(response["event"], str) or response.keys() & {
                    "id", "return", "error"
                }:
                    raise MonitorError("Invalid QMP event")
                continue
            if type(response.get("id")) is not int or response["id"] != self._sequence:
                raise MonitorError("Unexpected QMP response ID")
            if ("return" in response) == ("error" in response):
                raise MonitorError("Invalid QMP response")
            if "error" in response:
                error = response["error"]
                if not isinstance(error, dict) or not isinstance(error.get("desc"), str):
                    raise MonitorError("Invalid QMP error")
                raise CommandError(f"{command} failed: {error['desc']}")
            return response["return"]

    def _receive(self, deadline):
        # A single read can contain part of a frame, an event and the next reply.
        while True:
            if time.monotonic() >= deadline:
                raise MonitorError("QMP timeout")
            end = self._buffer.find(b"\n")
            if end >= 0:
                break
            remaining = _MAX_FRAME - len(self._buffer)
            if remaining == 0:
                raise MonitorError("QMP message too large")
            try:
                fd = self.reader.fileno()
                _wait(fd, select.POLLIN, deadline)
                chunk = os.read(fd, min(65536, remaining))
            except BlockingIOError:
                continue
            except ConnectionResetError as exc:
                if self._buffer:
                    raise MonitorError("Truncated QMP message") from exc
                raise MonitorClosed(f"QMP read failed: {exc}") from exc
            except (OSError, ValueError) as exc:
                raise MonitorError(f"QMP read failed: {exc}") from exc
            if not chunk:
                if self._buffer:
                    raise MonitorError("Unexpected EOF inside QMP message")
                raise MonitorClosed("Unexpected EOF on QMP reader")
            self._buffer.extend(chunk)
        frame = self._buffer[:end]
        del self._buffer[:end + 1]
        try:
            message = json.loads(frame.decode("utf-8"), parse_constant=_invalid_constant)
        except (ValueError, RecursionError) as exc:
            raise MonitorError("Invalid QMP JSON") from exc
        if not isinstance(message, dict):
            raise MonitorError("Expected a QMP object")
        return message
