# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise the selected Dimension runtime over pipes without booting a guest."""

from contextlib import contextmanager
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from admission import authorize, build_admission
from toolchain import has_tools


ROOT = Path(__file__).resolve().parents[1]
SCOPE = "tool.assistant agent session-1 guest-7 3"
INCARNATION = "private-guest-binding"
TAG = "decision-70"
ISSUE = f"issue status {SCOPE} 100 200 {INCARNATION} {TAG}"
CONSUME = f"consume status {SCOPE} 110 1 {INCARNATION} {TAG}"
GUEST_ACTIONS = ("start", "status", "pause", "resume", "shutdown",
                 "key-up", "key-down", "key-left", "key-right", "key-esc", "key-enter")


def find_sdk(kit):
    candidates = [
        ROOT / ".execute/djinn-runtime/nil-sdk/bin",
        kit / ".execute/toolchain/nil-sdk/bin",
    ]
    if compiler := shutil.which("nilcompiler"):
        candidates.append(Path(compiler).resolve().parent)
    if os.getenv("NIL_SDK"):
        candidates = [Path(os.environ["NIL_SDK"]).resolve()]
    for sdk in candidates:
        if (sdk / "nilstd/prelude.ny").is_file() and has_tools(sdk, "nilcompiler", "nilinterpreter"):
            return sdk.resolve()
    raise unittest.SkipTest("Set NIL_SDK to a flat NIL SDK for the admission tests")


class BuildTests(unittest.TestCase):
    def test_runtime_selection_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp)
            with patch.dict(os.environ, FISSION_APPROVAL_RUNTIME="auto"):
                with self.assertRaisesRegex(RuntimeError, "vm or native"):
                    build_admission(ROOT, None, scratch)
            for tool in ("nilcompiler", "nilinterpreter"):
                (scratch / tool).symlink_to(sys.executable)
            with patch.dict(os.environ, FISSION_APPROVAL_RUNTIME="native"):
                with self.assertRaisesRegex(RuntimeError, "nilassembler, nillinker"):
                    build_admission(ROOT, scratch, scratch)

    def test_failed_assembly_never_publishes_or_selects_an_old_worker(self):
        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp)
            sdk = scratch / "sdk"
            sdk.mkdir()
            for tool in ("nilcompiler", "nilinterpreter", "nilassembler", "nillinker"):
                (sdk / tool).symlink_to("/bin/false")
            previous = scratch / "approval.native"
            previous.write_bytes(b"previous")
            with patch.dict(os.environ, FISSION_APPROVAL_RUNTIME="native"), \
                    patch("admission._compile", return_value=scratch / "approval.nil"):
                with self.assertRaisesRegex(RuntimeError, "failed in nilassembler"):
                    build_admission(ROOT, sdk, scratch)
            self.assertEqual(previous.read_bytes(), b"previous")
            self.assertEqual(set(scratch.iterdir()), {sdk, previous})


class AdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sibling = ROOT.parent / "exec-anomalous-dimension"
        kit = Path(os.getenv("DIMENSION_ROOT") or sibling).resolve()
        module = kit / "code/anomalous.inventory/open.ny"
        if not module.is_file() or not os.access(kit / "dimension", os.X_OK):
            raise unittest.SkipTest("Set DIMENSION_ROOT to a kit with anomalous.inventory")
        if "pub fn check_inventory_receipt(" not in module.read_text(encoding="utf-8"):
            raise unittest.SkipTest("Dimension needs inventory admission sessions and receipts")
        for tool in ("bash", "jq"):
            if not shutil.which(tool):
                raise unittest.SkipTest(f"Dimension builds need {tool}")
        sdk = find_sdk(kit)
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.scratch = Path(temp.name)
        cls.sdk = sdk
        cls.command = build_admission(ROOT, sdk, cls.scratch)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.declaration = Path(temp.name) / "fission.nildata"
        self.source = (ROOT / "code/fission.nildata").read_bytes()
        self.declaration.write_bytes(self.source)

    @contextmanager
    def decision(self):
        # The production host gives each decision a fresh private process.
        worker = subprocess.Popen(
            [*self.command[:-1], self.declaration],
            cwd=self.declaration.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
        )
        try:
            yield lambda line, expected: self.exchange(worker, line, expected)
        finally:
            try:
                extra, _ = worker.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.communicate()
                self.fail("Admission worker did not exit at EOF")
            self.assertEqual(worker.returncode, 0)
            self.assertEqual(extra, b"")

    def exchange(self, worker, line, expected):
        # Observe each reply before sending the next request, while stdin remains open.
        worker.stdin.write((line + "\n").encode("ascii"))
        reply = bytearray()
        while not reply.endswith(b"\n"):
            stream = worker.stdout
            self.assertTrue(select.select([stream], [], [], 5)[0], f"No reply to {line}")
            chunk = stream.read(256)
            self.assertTrue(chunk, f"EOF after {line}")
            reply.extend(chunk)
            self.assertLessEqual(len(reply), 139)
        self.assertEqual(reply, (expected + "\n").encode("ascii"), line)

    def test_host_authorizes_only_the_selected_worker(self):
        declaration = ROOT / "code/fission.nildata"
        if os.getenv("FISSION_APPROVAL_RUNTIME", "vm") == "native":
            executable = self.scratch / "approval.native"
            self.assertEqual(self.command, [executable, declaration])
            self.assertEqual(list(self.scratch.iterdir()), [executable])
            # A standalone bundle relocates the executable and declaration together.
            installed = self.declaration.parent / "approval"
            shutil.copy2(executable, installed)
            command = [installed, self.declaration]
        else:
            self.assertEqual(self.command, [
                self.sdk / "nilinterpreter", "--no-ai", "--strict-bounds",
                self.scratch / "approval.nil", "--", declaration,
            ])
            command = self.command
        subject = ("tool.assistant", "agent", "session-1", "guest-7", 3, INCARNATION)
        deadline = time.monotonic_ns() // 1_000_000 + 30_000
        self.assertTrue(authorize(command, "pause", subject, lambda: subject, deadline))
        observations = iter((subject, None))
        self.assertFalse(authorize(command, "pause", subject, lambda: next(observations), deadline))

    def test_each_guest_action_has_one_public_receipt(self):
        for action in GUEST_ACTIONS:
            with self.subTest(action=action), self.decision() as send:
                tag = "receipt-" + action
                issue = f"issue {action} {SCOPE} 100 200 {INCARNATION} {tag}"
                consume = f"consume {action} {SCOPE} 110 1 {INCARNATION} {tag}"
                send(issue, "issued")
                send(consume, f"allowed {tag} 1")
                send(consume, "denied")
                send(issue, "denied")

    def test_attendance_is_required_for_every_guest_action(self):
        for action in GUEST_ACTIONS:
            with self.subTest(action=action), self.decision() as send:
                send(ISSUE.replace("status", action), "issued")
                send(f"consume {action} {SCOPE} 110 0 {INCARNATION} {TAG}", "denied")
                send(CONSUME.replace("status", action), "denied")

    def test_navigation_requires_the_exact_key_right_and_agent(self):
        issue = ISSUE.replace("status", "key-enter")
        consume = CONSUME.replace("status", "key-enter")
        for invalid in (issue.replace("key-enter", "key-a"), issue.replace("agent", "person")):
            with self.subTest(invalid=invalid), self.decision() as send:
                send(invalid, "denied")
        with self.decision() as send:
            send(issue, "issued")
            send(consume.replace("key-enter", "key-up"), "denied")
            send(consume, "denied")
        self.declaration.write_bytes(self.source.replace(b"fission.vm.key.enter", b"fission.vm.key.up"))
        with self.decision() as send:
            send(issue, "denied")

    def test_host_returns_a_verified_navigation_receipt_only_to_the_agent_session(self):
        subject = ("tool.assistant", "agent", "session-1", "guest-7", 3, INCARNATION)
        deadline = time.monotonic_ns() // 1_000_000 + 30_000
        tags = []
        self.assertTrue(authorize(self.command, "key-enter", subject, lambda: subject, deadline,
                                  on_receipt=lambda tag: tags.append(tag) is None))
        self.assertEqual(len(tags), 1)
        self.assertRegex(tags[0], r"^[a-f0-9]{32}$")
        person = ("uid.1", "person", *subject[2:])
        self.assertFalse(authorize(self.command, "key-enter", person, lambda: person, deadline))

    def test_person_and_maximum_length_public_tag(self):
        tag = "z" * 128
        with self.decision() as send:
            send(ISSUE.replace("agent", "person").replace(TAG, tag), "issued")
            send(CONSUME.replace("agent", "person").replace(TAG, tag), f"allowed {tag} 1")

    def test_eof_while_issued_exits_without_an_allow_reply(self):
        with self.decision() as send:
            send(ISSUE, "issued")

    def test_mismatches_and_expiry_spend_the_grant(self):
        for old, changed in (
            ("tool.assistant", "other"), ("agent", "person"), ("session-1", "session-2"),
            ("guest-7", "guest-8"), (" 3 ", " 4 "), ("status", "pause"),
            ("110", "99"), ("110", "200"), ("110", "201"), (" 1 ", " 2 "),
            (INCARNATION, "new-incarnation"), (TAG, "other-tag"),
        ):
            with self.subTest(field=old, replacement=changed), self.decision() as send:
                send(ISSUE, "issued")
                send(CONSUME.replace(old, changed), "denied")
                send(CONSUME, "denied")

    def test_revocation_and_malformed_attempts_close_pending_approval(self):
        with self.decision() as send:
            send(ISSUE, "issued")
            send("revoke", "revoked")
            send("revoke", "denied")
            send(CONSUME, "denied")
        for invalid in (
            ISSUE, "consume", CONSUME + " extra", CONSUME.rsplit(" ", 1)[0],
            f"consume status {SCOPE} 110 1",
        ):
            with self.subTest(invalid=invalid), self.decision() as send:
                send(ISSUE, "issued")
                send(invalid, "denied")
                send(CONSUME, "denied")

    def test_invalid_issue_never_releases_a_receipt(self):
        for invalid in (
            f"issue status {SCOPE} 100 200", ISSUE.rsplit(" ", 1)[0],
            ISSUE.replace("agent", "host"), ISSUE.replace(" 3 ", " 0 "),
            ISSUE.replace("200", "100"), ISSUE.replace("status", "screen"),
            ISSUE.replace(TAG, INCARNATION), ISSUE.replace(TAG, "guest-7"),
            ISSUE.replace(INCARNATION, "session-1"), ISSUE.replace(INCARNATION, "guest-7"),
            ISSUE.replace(TAG, "a" * 129), ISSUE.replace(INCARNATION, "bad/path"),
        ):
            with self.subTest(invalid=invalid), self.decision() as send:
                send(invalid, "denied")
                send(CONSUME, "denied")

    def test_declaration_is_checked_at_issue_and_again_at_dispatch(self):
        altered = self.source.replace(b"fission.vm.status.read", b"fission.vm.shutdown")
        self.assertNotEqual(altered, self.source)
        self.declaration.write_bytes(altered)
        with self.decision() as send:
            send(ISSUE, "denied")
        self.declaration.write_bytes(self.source)
        with self.decision() as send:
            send(ISSUE, "issued")
            self.declaration.write_bytes(self.source + b"\n")
            send(CONSUME, "denied")
            self.declaration.write_bytes(self.source)
            send(CONSUME, "denied")


if __name__ == "__main__":
    unittest.main()
