# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Compare the operator's decisions with the live pipe and private history on Xvfb."""

from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from startup_smoke import before_boot, click, wait_panel, window, xdo


@contextmanager
def graphical(command, base):
    with subprocess.Popen(command, env=dict(os.environ, TMPDIR=str(base)), bufsize=0,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            yield process, window(process)
            if process.wait(timeout=15) or process.stdout.read():
                raise RuntimeError("Unexpected exit or output from Fission.")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
    if list(base.glob("fission-*")):
        raise RuntimeError("The history test left session files behind.")


def exercise(launcher, image, base, record):
    def history():
        return json.loads(subprocess.check_output([launcher, "--json", "history", record], timeout=15))

    expected = []
    command = [launcher, "--json", "desk", image, "--accel", "tcg", "--requests", "--record", record]
    with graphical(command, base) as (desk, screen):
        guest = wait_panel(desk, base, "running")[10]

        def request(action, before, allow):
            desk.stdin.write((action + "\n").encode("ascii"))
            panel = wait_panel(desk, base, before, action)
            rows = history()["entries"]
            pending = dict(generation=int(panel[11]), action=action, decision="pending", outcome="none", tag=None)
            if len(rows) != len(expected) + 1 or rows[-1] != dict(pending, time=rows[-1]["time"]):
                raise RuntimeError(f"Unexpected live history for {action}.")
            xdo("key", "Return")
            if select.select([desk.stdout], [], [], 0.2)[0]:
                raise RuntimeError(f"Received a reply before deciding {action}.")
            click(screen, 810 if allow else 1091, 616)
            receipt = {"event": "completed", "action": action} if allow else {"event": "denied"}
            if allow and action == "status":
                receipt["state"] = before
            if not select.select([desk.stdout], [], [], 15)[0] or json.loads(desk.stdout.read(4096)) != receipt:
                raise RuntimeError(f"Missing or incorrect receipt for {action}.")
            expected.append(dict(time=rows[-1]["time"], generation=int(panel[11]), action=action,
                                 decision="allowed" if allow else "denied", outcome="completed" if allow else "none"))

        request("pause", "running", False)
        request("status", "running", True)
        request("pause", "running", True)
        request("resume", "paused", False)
        request("status", "paused", True)
        request("resume", "paused", True)
        request("shutdown", "running", True)

    data = record.read_bytes()
    private = stat.S_IMODE(record.stat().st_mode) == 0o600
    if not private or any(s in data for s in (b"running", b"paused", os.fsencode(image))):
        raise RuntimeError("The file was not private or contained guest state or a media path.")
    report = history()
    rows = report.pop("entries")
    if report != dict(event="history", guest=guest, source="pipe") or not re.fullmatch("[A-F0-9]{10}", guest):
        raise RuntimeError("History did not identify the selected guest and request source.")
    tags = set()
    for row, wanted in zip(rows, expected, strict=True):
        datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S")
        tag = row.pop("tag")
        if row != wanted:
            raise RuntimeError(f"History did not match the review and receipt for {wanted}.")
        if row["decision"] == "allowed":
            if not re.fullmatch("[a-f0-9]{32}", tag or "") or tag in tags:
                raise RuntimeError("Missing or reused Dimension receipt tag.")
            tags.add(tag)
        elif tag is not None:
            raise RuntimeError("A denied request acquired a receipt tag.")

    with graphical([launcher, "history", record, "--window"], base) as (viewer, _):
        before_boot(viewer, base)
        xdo("key", "o", "n", "t", "Escape")
    if record.read_bytes() != data:
        raise RuntimeError("Reading the history changed the record.")


if __name__ == "__main__":
    app, medium, scratch = sys.argv[1:]
    with tempfile.TemporaryDirectory(dir=scratch, prefix="Private history ") as directory:
        exercise(app, medium, Path(scratch), Path(directory) / "Guest history")
    print("Verified private history against seven live reviews and reopened it without a guest.")
