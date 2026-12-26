# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Exercise the real Dimension worker over pipes without booting a guest."""

import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCOPE = "tool.assistant agent session-1 guest-7 3"
ISSUE = f"issue status {SCOPE} 100 200"
CONSUME = f"consume status {SCOPE} 110 1"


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
        if (sdk / "nilstd").is_dir() and all(
            os.access(sdk / tool, os.X_OK) for tool in ("nilcompiler", "nilinterpreter")
        ):
            return sdk
    raise unittest.SkipTest("Set NIL_SDK to a flat NIL SDK for the admission tests")


class AdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sibling = ROOT.parent / "exec-anomalous-dimension"
        kit = Path(os.getenv("DIMENSION_ROOT") or sibling).resolve()
        if not (kit / "code/anomalous.admission/open.ny").is_file() or not os.access(
            kit / "dimension", os.X_OK
        ):
            raise unittest.SkipTest("Set DIMENSION_ROOT to a kit with anomalous.admission")
        for tool in ("bash", "jq"):
            if not shutil.which(tool):
                raise unittest.SkipTest(f"Dimension builds need {tool}")
        sdk = find_sdk(kit)
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.program = Path(temp.name) / "approval.nil"
        cls.interpreter = sdk / "nilinterpreter"
        subprocess.run(
            [kit / "dimension", "build", ROOT / "code/approval.ny", cls.program,
             "anomalous.admission"],
            env=dict(os.environ, NIL_SDK=str(sdk)), check=True, timeout=90,
            stdout=subprocess.DEVNULL,
        )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.declaration = Path(temp.name) / "fission.nildata"
        self.source = (ROOT / "code/fission.nildata").read_bytes()
        self.declaration.write_bytes(self.source)
        self.worker = subprocess.Popen(
            [self.interpreter, "--no-ai", "--strict-bounds", self.program, "--", self.declaration],
            cwd=temp.name, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
        )
        self.addCleanup(self.stop_worker)

    def stop_worker(self):
        try:
            extra, _ = self.worker.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self.worker.kill()
            self.worker.communicate()
            self.fail("Admission worker did not exit at EOF")
        self.assertEqual(self.worker.returncode, 0)
        self.assertEqual(extra, b"")

    def exchange(self, line, expected):
        # A reply must arrive before the next command, with the input pipe still open.
        self.worker.stdin.write((line + "\n").encode("ascii"))
        reply = bytearray()
        while not reply.endswith(b"\n"):
            stream = self.worker.stdout
            self.assertTrue(select.select([stream], [], [], 5)[0], f"No reply to {line}")
            chunk = stream.read(32)
            self.assertTrue(chunk, f"EOF after {line}")
            reply.extend(chunk)
            self.assertLessEqual(len(reply), 32)
        self.assertEqual(reply, (expected + "\n").encode("ascii"), line)

    def test_each_guest_action_requires_one_fresh_approval(self):
        for action in ("start", "status", "pause", "resume", "shutdown"):
            with self.subTest(action=action):
                use = f"consume {action} {SCOPE} 110 1"
                self.exchange(f"issue {action} {SCOPE} 100 200", "issued")
                self.exchange(use, "allowed")
                self.exchange(use, "denied")
                self.exchange(f"issue {action} {SCOPE} 100 200", "issued")
                self.exchange(f"consume {action} {SCOPE} 110 0", "denied")
                self.exchange(use, "denied")

    def test_eof_while_issued_exits_without_an_allow_reply(self):
        # The registered cleanup sends EOF, checks the exit status and
        # rejects any additional reply, just as it does for an idle worker.
        self.exchange(ISSUE, "issued")

    def test_mismatches_and_expiry_spend_the_grant(self):
        for old, changed in (
            ("tool.assistant", "other"), ("agent", "person"), ("session-1", "session-2"),
            ("guest-7", "guest-8"), (" 3 ", " 4 "), ("status", "pause"),
            ("110", "99"), ("110", "200"), ("110", "201"),
        ):
            with self.subTest(field=old, replacement=changed):
                self.exchange(ISSUE, "issued")
                self.exchange(CONSUME.replace(old, changed), "denied")
                self.exchange(CONSUME, "denied")

    def test_revocation_and_malformed_attempts_close_pending_approval(self):
        self.exchange(ISSUE, "issued")
        self.exchange("revoke", "revoked")
        self.exchange("revoke", "denied")
        self.exchange(CONSUME, "denied")
        for invalid in (ISSUE, "consume", CONSUME + " extra", CONSUME[:-1] + "2"):
            with self.subTest(invalid=invalid):
                self.exchange(ISSUE, "issued")
                self.exchange(invalid, "denied")
                self.exchange(CONSUME, "denied")

    def test_invalid_subject_lifetime_and_unknown_verb(self):
        for old, changed in (
            ("agent", "host"), (" 3 ", " 0 "), ("200", "100"), ("status", "screen")
        ):
            with self.subTest(field=old):
                self.exchange(ISSUE.replace(old, changed), "denied")
                self.exchange(CONSUME, "denied")

    def test_declaration_is_checked_at_issue_and_again_at_dispatch(self):
        altered = self.source.replace(b"fission.vm.status.read", b"fission.vm.shutdown")
        self.assertNotEqual(altered, self.source)
        self.declaration.write_bytes(altered)
        self.exchange(ISSUE, "denied")
        self.declaration.write_bytes(self.source)
        self.exchange(ISSUE, "issued")
        self.declaration.write_bytes(self.source + b"\n")
        self.exchange(CONSUME, "denied")
        self.declaration.write_bytes(self.source)
        self.exchange(CONSUME, "denied")


if __name__ == "__main__":
    unittest.main()
