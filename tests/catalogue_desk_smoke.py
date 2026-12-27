# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Open a reviewed placement on a private display and withdraw it during setup."""

import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from snapshot_smoke import save_dialog
from startup_smoke import before_boot, click, wait_panel, window, xdo


def exercise(launcher, image, base):
    store = base / "Desk catalogue"

    def cards(operation, *options):
        return json.loads(subprocess.check_output([launcher, "--json", "cards", operation, store, *options],
                                                  stdin=subprocess.DEVNULL, timeout=45))

    def publish(*options):
        plan = cards("plan", *options)
        return cards("apply", *options, "--approve", plan["digest"])

    cards("init")
    current = publish()
    for scenario in ("cancel", "withdraw", "boot"):
        env = dict(os.environ, HOME=str(base), TMPDIR=str(base), GDK_BACKEND="x11",
                   DBUS_SESSION_BUS_ADDRESS="disabled:")
        marker = base / "unexpected-launch"
        if scenario == "withdraw":
            # Record even a short-lived provider launch after withdrawal.
            probe = base / "qemu-system-x86_64"
            probe.write_text('#!/bin/sh\ntouch "$HOME/unexpected-launch"\nexit 1\n')
            probe.chmod(0o700)
            env["PATH"] = str(base) + os.pathsep + env["PATH"]
        command = [launcher, "cards", "open", store, image]
        process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            window(process)
            before_boot(process, base)
            record, = base.glob("fission-ny-*/catalogue")
            expected = (f"{current['revision']}|{current['artifact_sha256']}|500|"
                        "org.anomalous.fission.status|org.anomalous.fission.lifecycle")
            if record.read_text(encoding="ascii") != expected:
                raise RuntimeError("The window did not receive the reviewed placement.")
            if scenario == "cancel":
                xdo("key", "t", "Escape")
            else:
                xdo("key", "o")
                window(process)
                before_boot(process, base)
                setup, = base.glob("fission-ny-*/setup")
                if setup.read_text(encoding="ascii").split("|")[3] == "kvm":
                    xdo("key", "a")
                if scenario == "withdraw":
                    publish("--withdraw")
                xdo("key", "v", "s")
                if scenario == "withdraw":
                    save_dialog("Could not open image")
                else:
                    wait_panel(process, base, "running")
                    live = window(process)
                    xdo("key", "p")
                    wait_panel(process, base, "paused")
                    xdo("key", "q")
                    wait_panel(process, base, "paused", "end")
                    click(live, 810, 616)
            out, err = process.communicate(timeout=15)
            if out or process.returncode != int(scenario == "withdraw") or marker.exists():
                raise RuntimeError(f"Unexpected {scenario} result: {process.returncode}, {out!r}, {err!r}")
            if scenario == "withdraw":
                if b"registered overview changed" not in err:
                    raise RuntimeError(f"Expected the withdrawal to stop startup, got {err!r}")
                current = publish()
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            process.stdout.close()
            process.stderr.close()
        if list(base.glob("fission-*")):
            raise RuntimeError("Catalogue or guest scratch survived termination.")


if __name__ == "__main__":
    app, medium, scratch = sys.argv[1:]
    exercise(app, medium, Path(scratch))
    print("Verified catalogue cancellation, withdrawal before launch, reinstallation and a TCG boot.")
