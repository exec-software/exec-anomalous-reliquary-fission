# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

from array import array
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from monitor import CommandError, Monitor, MonitorClosed, MonitorError


class MonitorTests(unittest.TestCase):
    def setUp(self):
        client, self.peer = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(self.peer.close)
        self.peer.settimeout(1)
        self.commands = self.peer.makefile("rb")
        self.addCleanup(self.commands.close)
        self.monitor = Monitor(client, client)

    def test_handshake_events_and_correlated_replies(self):
        self.peer.sendall(
            b'{"QMP":{"version":{},"capabilities":[]}}\r\n'
            b'{"return":{},"id":1}\r\n'
            b'{"event":"RESUME"}\r\n'
            b'{"return":{"running":true},"id":2}\r\n'
            b'{"return":[],"id":3}\r\n'
        )
        self.monitor.handshake()
        self.assertEqual(
            json.loads(self.commands.readline()), {"execute": "qmp_capabilities", "id": 1}
        )
        self.assertEqual(self.monitor.execute("query-status"), {"running": True})
        self.assertEqual(json.loads(self.commands.readline()), {"execute": "query-status", "id": 2})
        args = {"name": 'quoted "value"\nline'}
        self.assertEqual(self.monitor.execute("example", args), [])
        self.assertEqual(
            json.loads(self.commands.readline()), {"execute": "example", "arguments": args, "id": 3}
        )

    def test_error_response(self):
        self.peer.sendall(b'{"error":{"class":"GenericError","desc":"busy"},"id":1}\n')
        with self.assertRaisesRegex(CommandError, "stop failed: busy"):
            self.monitor.execute("stop")
        self.peer.sendall(b'{"return":{"status":"running"},"id":2}\n')
        self.assertEqual(self.monitor.execute("query-status"), {"status": "running"})

    def test_display_transfers_one_connected_peer_even_after_a_short_write(self):
        self.peer.sendall(b'{"return":{},"id":1}\n{"return":{},"id":2}\n')
        original = socket.socket.sendmsg

        def partial(channel, data, ancillary):
            return original(channel, [data[0][:1]], ancillary)

        with patch.object(socket.socket, "sendmsg", partial), self.monitor.connect_display() as local:
            start, ancillary, flags, _ = self.peer.recvmsg(1, socket.CMSG_SPACE(16))
            self.assertFalse(flags & socket.MSG_CTRUNC)
            (level, kind, rights), = ancillary
            self.assertEqual((level, kind), (socket.SOL_SOCKET, socket.SCM_RIGHTS))
            fd, = array("i", rights)
            with socket.socket(fileno=fd) as remote:
                self.assertEqual(json.loads(start + self.commands.readline()),
                                 {"id": 1, "execute": "getfd", "arguments": {"fdname": "screen"}})
                self.assertEqual(json.loads(self.commands.readline()),
                                 {"id": 2, "execute": "add_client",
                                  "arguments": {"protocol": "vnc", "fdname": "screen"}})
                local.settimeout(1)
                remote.sendall(b"pixels")
                self.assertEqual(local.recv(6), b"pixels")
            self.assertEqual(local.recv(1), b"")

    def test_refused_viewer_releases_the_name_without_losing_monitor_sync(self):
        self.peer.sendall(b'{"id":1,"return":{}}\n{"id":2,"error":{"desc":"declined"}}\n'
                          b'{"id":3,"error":{"desc":"already consumed"}}\n{"id":4,"return":{}}\n')
        with self.assertRaisesRegex(CommandError, "declined"):
            self.monitor.connect_display()
        self.assertEqual(self.monitor.execute("query-status"), {})
        self.assertEqual([json.loads(self.commands.readline())["execute"] for _ in range(4)],
                         ["getfd", "add_client", "closefd", "query-status"])

    def test_failed_monitor_never_tries_to_clean_up_over_the_unusable_channel(self):
        self.peer.sendall(b'{"id":1,"return":{}}\n{"id":20,"return":{}}\n')
        with self.assertRaisesRegex(MonitorError, "response ID"):
            self.monitor.connect_display()
        self.assertEqual(self.monitor._sequence, 2)

    def test_invalid_greeting(self):
        self.peer.sendall(b'{"return":{}}\n')
        with self.assertRaisesRegex(MonitorError, "greeting"):
            self.monitor.handshake()

    def test_rejects_mismatched_id(self):
        self.peer.sendall(b'{"return":{},"id":2}\n')
        with self.assertRaisesRegex(MonitorError, "response ID"):
            self.monitor.execute("quit")

    def test_invalid_json_and_wrong_response_types(self):
        for message in (
            b'{"id":true,"return":{}}',
            b'{"id":2}',
            b'{"id":3,"return":NaN}',
            b'{"id":4,"event":"STOP","return":{}}',
            b"not json",
            b"\xff",
            b"[]",
        ):
            with self.subTest(message=message):
                self.peer.sendall(message + b"\n")
                with self.assertRaises(MonitorError):
                    self.monitor.execute("query-status")

    def test_invalid_input_fails_before_writing(self):
        for timeout in (0, -1, float("nan"), float("inf"), 1 << 99):
            with self.subTest(timeout=timeout), self.assertRaises(MonitorError):
                self.monitor.execute("query-status", timeout=timeout)
        with self.assertRaisesRegex(MonitorError, "request"):
            self.monitor.execute("bad", {"number": float("nan")})

    def test_eof_mid_message(self):
        self.peer.sendall(b'{"return":')
        self.peer.shutdown(socket.SHUT_WR)
        with self.assertRaisesRegex(MonitorError, "EOF") as failure:
            self.monitor.execute("stop")
        self.assertNotIsInstance(failure.exception, MonitorClosed)

    def test_disconnect_before_a_response_is_distinct_from_a_truncated_frame(self):
        self.peer.shutdown(socket.SHUT_WR)
        with self.assertRaisesRegex(MonitorClosed, "EOF"):
            self.monitor.execute("query-status")

    def test_peer_stopped_reading_before_the_next_status_request(self):
        self.peer.shutdown(socket.SHUT_RD)
        with self.assertRaisesRegex(MonitorClosed, "write failed"):
            self.monitor.execute("query-status")

    def test_partial_line_times_out(self):
        self.peer.sendall(b'{"event":"STOP"}\n{"return":')
        with self.assertRaisesRegex(MonitorError, "timeout"):
            self.monitor.execute("stop", timeout=0.03)

    def test_blocked_write_times_out(self):
        self.monitor.writer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with self.assertRaisesRegex(MonitorError, "timeout"):
            self.monitor.execute("example", {"value": "x" * 200000}, timeout=0.05)

    @patch("monitor._MAX_FRAME", 128)
    def test_both_frame_limits(self):
        with self.assertRaisesRegex(MonitorError, "request too large"):
            self.monitor.execute("example", {"value": "x" * 128})
        self.peer.sendall(b"x" * 128)
        with self.assertRaisesRegex(MonitorError, "message too large"):
            self.monitor.handshake()

    def test_closed_stream(self):
        self.monitor.reader.close()
        with self.assertRaisesRegex(MonitorError, "read failed"):
            self.monitor.handshake()


if __name__ == "__main__":
    unittest.main()
