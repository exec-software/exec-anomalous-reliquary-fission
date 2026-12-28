# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Withdraw a running guest's reviewed catalogue on the private test display."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assistant_smoke import wait_for
from history_smoke import graphical
from startup_smoke import before_boot, click, wait_panel, window, xdo


def exercise(launcher, image, base):
    store = base / "Assistant catalogue"
    record = base / "Reviews"

    def query(*args):
        return json.loads(subprocess.check_output([launcher, "--json", *args],
                                                  stdin=subprocess.DEVNULL, timeout=30))

    def publish(*options):
        plan = query("cards", "plan", store, *options)
        return query("cards", "apply", store, *options, "--approve", plan["digest"])

    def launch(desk):
        before_boot(desk, base)
        xdo("key", "o")
        window(desk)
        before_boot(desk, base)
        setup, = base.glob("fission-ny-*/setup")
        if setup.read_text(encoding="ascii").split("|")[3] == "kvm":
            xdo("key", "a")
        xdo("key", "v", "s")
        wait_for(desk, base, "running", timeout=150)
        return window(desk)

    def ask_pause():
        xdo("key", "slash")
        xdo("type", "--delay", "45", "Please pause this guest")
        xdo("key", "Return")
        wait_for(desk, base, "running", "pause")

    query("cards", "init", store)
    original = publish()
    command = [launcher, "cards", "open", "--assistant", os.environ["FISSION_TEST_MODEL"],
               "--record", record, "--", store, image]
    with graphical(command, base) as (desk, _):
        live = launch(desk)
        ask_pause()
        click(live, 810, 616)
        wait_for(desk, base, "paused")
        xdo("key", "p")
        wait_for(desk, base, "running")

        ask_pause()
        pending = wait_panel(desk, base, "running", "pause")
        publish("--withdraw")
        wait_for(desk, base, "running", channel="withdrawn", timeout=6)
        first, second = query("history", record)["entries"]
        results = [(row["action"], row["decision"], row["outcome"]) for row in (first, second)]
        if (results != [("pause", "allowed", "completed"), ("pause", "cancelled", "none")]
                or not first["tag"] or second["tag"] is not None):
            raise RuntimeError("The history did not distinguish approval from catalogue withdrawal.")

        replacement = publish()
        if (replacement["artifact_sha256"] != original["artifact_sha256"]
                or replacement["revision"] <= original["revision"]):
            raise RuntimeError("Expected a fresh registration of the same build.")
        click(live, 810, 616)  # The previous Allow once button.
        time.sleep(1.2)  # Let the next periodic QMP observation reach the desk.
        wait_for(desk, base, "running", channel="withdrawn", timeout=3)
        current = wait_panel(desk, base, "running")
        if current[4] != "tcg" or current[10:12] != pending[10:12]:
            raise RuntimeError("The guest or its generation changed across withdrawal.")
        xdo("key", "p")
        wait_for(desk, base, "paused", channel="withdrawn")
        xdo("key", "p")
        wait_for(desk, base, "running", channel="withdrawn")
        xdo("key", "q")
        wait_for(desk, base, "running", "end", channel="withdrawn")
        click(live, 810, 616)
    if query("history", record)["entries"] != [first, second]:
        raise RuntimeError("A retired request produced another assistant decision.")

    # Replace the registration while a draft is being typed. The remainder
    # of the sentence must not turn into Pause or Quit keyboard shortcuts.
    draft = base / "Interrupted"
    command[command.index(record)] = draft
    with graphical(command, base) as (desk, _):
        live = launch(desk)
        xdo("key", "slash")
        xdo("type", "--delay", "45", "Please ")
        publish()
        wait_for(desk, base, "running", channel="withdrawn", timeout=6)
        xdo("type", "--delay", "45", "pause q")
        time.sleep(1.2)
        wait_for(desk, base, "running", channel="withdrawn", timeout=3)
        xdo("key", "Escape", "p")
        wait_for(desk, base, "paused", channel="withdrawn")
        xdo("key", "q")
        wait_for(desk, base, "paused", "end", channel="withdrawn")
        click(live, 810, 616)
    if query("history", draft)["entries"]:
        raise RuntimeError("An interrupted draft reached human review.")


if __name__ == "__main__":
    app, medium, scratch = sys.argv[1:]
    with tempfile.TemporaryDirectory(dir=scratch, prefix="Private assistant ") as directory:
        exercise(app, medium, Path(directory))
    print("Withdrew a pending model request. Reinstallation cleared a draft and preserved manual control.")
