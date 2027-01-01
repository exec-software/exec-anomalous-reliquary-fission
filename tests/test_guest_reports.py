# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Guest COM1 observations are untrusted, bounded and local to one VM."""

import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from monitor import MonitorError
from provider import SerialWitness, Session


def record(name, **fields):
    row = dict(schema=1, event=name, level="info")
    row.update(fields)
    return json.dumps(row).encode("ascii") + b"\r\n"


def halt(name="kernel.exception", **fields):
    row = dict(level="fatal", disposition="halted")
    row.update(fields)
    return record(name, **row)


def observe(data, event=None):
    session = Session.__new__(Session)
    session.process = Mock()
    session.process.poll.return_value = None
    sender, reader = socket.socketpair()
    with sender, reader:
        session.witness = SerialWitness(reader, event)
        sender.sendall(data)
        sender.shutdown(socket.SHUT_WR)
        session.witness.watch()
    return session


class GuestReportTests(unittest.TestCase):
    def test_milestones_survive_a_later_generic_boot_notice(self):
        for name, code in (("boot.ready", "boot"), ("bootstrap_shell.ready", "shell"),
                           ("desktop_dev.ready", "desktop"), ("workspace_service.frame_presented", "workspace")):
            with self.subTest(name=name):
                stream = record(name, detail="untrusted|guest") + record("boot.ready")
                self.assertEqual(observe(stream).witness.report, code)
        self.assertIsNone(observe(record("workspace_service.ready")).witness.report)
        self.assertIsNone(observe(record("boot.ready", level="error")).witness.report)
        self.assertIsNone(observe(b"").witness.report)

    def test_reject_malformed_ambiguous_and_unterminated_records(self):
        ready = record("boot.ready")
        data = (b'{"schema":1,"event":"boot.ready","event":"boot.ready"}\n'
                b'{"schema":1,"event":"boot.ready","nested":{"n":0,"n":1}}\n'
                b'{"schema":1,"event":"boot.ready","x":"\xff"}\n'
                b'{"schema":1,"event":"boot.ready","x":NaN}\n'
                b'{"schema":1,"event":[]}\n' + record("boot.ready", schema=True)
                + record("boot.ready", schema=1.0) + record("boot.ready", schema="1")
                + b"{" + b"[" * 2500 + b"\n" + b"x" * 8192 + ready + ready.rstrip())
        witness = observe(data, "boot.ready").witness
        self.assertFalse(witness.resolved.is_set())
        self.assertIsNone(witness.report)

    def test_only_a_complete_bounded_line_can_resolve_the_wait(self):
        ready = record("boot.ready")
        limit = ready[:-2].ljust(8191) + b"\n"
        self.assertEqual(observe(limit).witness.report, "boot")
        too_long = limit[:-1] + b" \n"
        session = observe(too_long + b"x" * 8192 + halt() + ready, "boot.ready")
        session.wait_for_event(0)
        self.assertEqual(session.witness.report, "boot")

    def test_contained_expected_and_incomplete_faults_are_not_terminal(self):
        data = (halt(disposition="contained_test") + halt(disposition="expected")
                + halt(level="error") + halt("kernel.warning") + halt(schema=2))
        self.assertIsNone(observe(data).witness.report)
        session = observe(data + record("fixture.ready"), "fixture.ready")
        session.wait_for_event(0)
        session.settle(0)

    def test_the_first_halt_wins_and_only_an_integer_vector_is_shown(self):
        for vector in (0, 13, 255, -1, 256, True, 1.5, "13", None, ["private"]):
            with self.subTest(vector=vector):
                session = observe(halt(vector=vector, kind="private") + record("boot.ready")
                                  + halt(vector=42), "boot.ready")
                self.assertEqual(session.witness.report, "halted")
                with self.assertRaises(MonitorError) as error:
                    session.wait_for_event(0)
                detail = f" (vector {vector})" if type(vector) is int and 0 <= vector <= 255 else ""
                self.assertEqual(str(error.exception),
                                 f"Guest reported kernel.exception{detail} and halted during startup.")

    def test_nested_halt_stops_other_waits_but_can_be_observed_explicitly(self):
        data = halt("kernel.exception.nested")
        with self.assertRaisesRegex(MonitorError, "kernel.exception.nested"):
            observe(data, "kernel.exception").wait_for_event(0)
        probe = observe(data, "kernel.exception.nested")
        probe.wait_for_event(0)
        probe.settle(0)

    def test_a_match_before_a_halt_resolves_in_wire_order_but_fails_settling(self):
        data = record("boot.ready") + halt()
        session = observe(data, "boot.ready")
        session.wait_for_event(0)
        with self.assertRaisesRegex(MonitorError, "halted"):
            session.settle(0)
        lifecycle = observe(data)
        lifecycle.settle(0)
        self.assertEqual(lifecycle.witness.report, "halted")
        self.assertIsNone(observe(b"").witness.report)
