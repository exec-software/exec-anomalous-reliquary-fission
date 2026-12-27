# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check the exact protocol between the native catalogue, display and launcher."""

from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
import catalogue
from provider import Refused
from startup import review_catalogue


BUILD = "a" * 64
REVIEW = "b" * 64
ROWS = tuple(catalogue.COMMANDS)
SELECTED = catalogue.Selection(2, REVIEW, BUILD, 500, ROWS)


def reply(header, commands=(), *, action="list", query=""):
    data = ("\n".join([header, *commands]) + "\n").encode("ascii")
    return catalogue._reply(data, action, BUILD, REVIEW, query)


class CatalogueTests(unittest.TestCase):
    def test_whole_placement_or_filtered_commands(self):
        header = f"ok 2 {REVIEW} {BUILD} 500"
        self.assertEqual(reply(header, ROWS), SELECTED)
        self.assertEqual(reply(header, ROWS[3:], query="pause").commands, ROWS[3:])
        self.assertEqual(reply(header, query="missing").commands, ())
        for rows in ((), ROWS[1:], ROWS[::-1], ROWS + ("",), ROWS + (ROWS[0],)):
            with self.subTest(rows=rows), self.assertRaises(RuntimeError):
                reply(header, rows)
        for rows in ((ROWS[0], ROWS[0]), ("place.org.anomalous.fission.host",)):
            with self.assertRaises(RuntimeError):
                reply(header, rows, query="vm")

    def test_malformed_or_unconfirmed_edition(self):
        for bad in (f"ok 0 {REVIEW} {BUILD} 500", f"ok 02 {REVIEW} {BUILD} 500",
                    f"ok {2**63} {REVIEW} {BUILD} 500", f"ok 2 {REVIEW} {REVIEW} 500",
                    f"ok 2 {REVIEW} {BUILD} 0", f"ok 2 {REVIEW} - 500"):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                reply(bad, ROWS)
        for operation, header in (("apply", f"ok 2 {BUILD} {BUILD} 0"),
                                  ("withdraw", f"ok 3 {REVIEW} {BUILD} 0"),
                                  ("init", f"ok 3 {REVIEW} - 0")):
            with self.assertRaises(RuntimeError):
                reply(header, action=operation)

    def test_recheck_rejects_reinstallation_of_identical_bytes(self):
        updated = replace(SELECTED, revision=4, digest="c" * 64)
        with patch.object(catalogue, "catalogue", side_effect=[SELECTED, updated]), \
             patch.object(catalogue.Registration, "current", return_value=True):
            registration = catalogue.Registration(Path("prefix"), Path("store"), SELECTED, ())
            registration.recheck()
            with self.assertRaisesRegex(ValueError, "registered overview changed"):
                registration.recheck()

    def test_display_only_opens_setup_or_cancels(self):
        with patch("startup._display", return_value=b"open\n") as display:
            self.assertTrue(review_catalogue(["desk"], Path("scratch"), SELECTED))
            display.assert_called_once_with(["desk"], Path("scratch"), (
                2, BUILD, 500, "org.anomalous.fission.status", "org.anomalous.fission.lifecycle"), "catalogue")
            display.return_value = b"cancel\n"
            self.assertFalse(review_catalogue(["desk"], Path("scratch"), SELECTED))
            for result in (b"open", b"start\n", b"open\nopen\n", b"open\nextra.img\n"):
                display.return_value = result
                with self.assertRaises(Refused):
                    review_catalogue(["desk"], Path("scratch"), SELECTED)
