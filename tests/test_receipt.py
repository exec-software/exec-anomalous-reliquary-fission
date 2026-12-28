# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""A provider accepts only the current private worker's exact decision."""

from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from admission import authorize


SUBJECT = ("operator", "person", "person.session", "guest", 3, "private-incarnation")
WORKER = """
import sys
request = input().split()
assert len(request) == 11
assert request[:7] == ["issue", "pause", "operator", "person", "person.session", "guest", "3"]
tag = request[-1]
assert request[-2] == "private-incarnation" and tag not in request[:-1]
print("issued", flush=True)
line = input()
if line == "revoke":
    print("revoked", flush=True)
    raise SystemExit(0)
consume = line.split()
assert consume[0] == "consume" and consume[1:7] == request[1:7]
assert consume[8:] == ["1", "private-incarnation", tag]
"""


class ReceiptTests(unittest.TestCase):
    def check_reply(self, response, resolve=lambda: SUBJECT, on_receipt=None):
        deadline = time.monotonic_ns() // 1_000_000 + 5000
        return authorize([sys.executable, "-I", "-B", "-c", WORKER + response],
                         "pause", SUBJECT, resolve, deadline, on_receipt=on_receipt)

    def test_exact_tag_and_sequence_required(self):
        self.assertTrue(self.check_reply('print("allowed", tag, 1)'))
        self.assertFalse(self.check_reply('print("denied")'))
        for response in ('print("allowed")', 'print("allowed", tag, 2)',
                         'print("allowed", "other", 1)', 'print("allowed", tag, 1, "extra")',
                         'print("allowed", tag, 1); print("allowed", tag, 1)',
                         'print("allowed", tag, 1); sys.exit(2)'):
            with self.subTest(response=response), self.assertRaises(RuntimeError):
                self.check_reply(response)

    def test_only_a_clean_worker_can_report_a_tag_and_a_failed_write_blocks_use(self):
        recorded = []

        def save(tag):
            recorded.append(tag)
            return False

        self.assertFalse(self.check_reply('print("denied")', on_receipt=save))
        with self.assertRaises(RuntimeError):
            self.check_reply('print("allowed", tag, 1); sys.exit(1)', on_receipt=save)
        self.assertEqual(recorded, [])
        self.assertFalse(self.check_reply('print("allowed", tag, 1)', on_receipt=save))
        self.assertEqual(len(recorded), 1)
        self.assertRegex(recorded[0], "^[0-9a-f]{32}$")

    def test_disappearing_or_replaced_caller_is_revoked(self):
        for changed in (None, (*SUBJECT[:-1], "new-incarnation")):
            observations = iter((SUBJECT, changed))
            self.assertFalse(self.check_reply('sys.exit(1)', lambda: next(observations)))

    def test_bad_bindings_cannot_start_a_worker(self):
        with patch("admission.subprocess.Popen") as spawn:
            for malformed in (SUBJECT[:-1], (*SUBJECT[:-1], "other tag"), (*SUBJECT[:-1], "")):
                self.assertFalse(authorize([], "pause", malformed, lambda: malformed, 2**62))
            spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
