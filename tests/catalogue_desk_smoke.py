# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Open an image or a saved machine from a reviewed placement on a private display."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from saved_smoke import STORAGE_FIELD, focus_dialog
from snapshot_smoke import save_dialog
from startup_smoke import before_boot, click, wait_panel, window, xdo
from test_saved_session import boot_sector


def browse_library(process, screen, base, machine, *, mouse):
    if mouse:
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        click(screen, int(geometry["WIDTH"]) * 750 // 1000, int(geometry["HEIGHT"]) * 720 // 1000)
    else:
        xdo("key", "l")
    focus_dialog("Open machine library$")
    # The private home is the library. Avoid GTK completing the path
    # to its only child and selecting the machine directory itself.
    xdo("key", "alt+Home")
    time.sleep(0.8)
    xdo("key", "Return")
    window(process)
    before_boot(process, base)
    record, = base.glob("fission-ny-*/library")
    _, item = record.read_text(encoding="ascii").splitlines()
    row = item.split("|")
    if row[:2] != ["machine", machine.stem] or row[-1] != "ready":
        raise RuntimeError(f"Expected the saved machine in the selected library, got {item!r}.")


def exercise(launcher, image, base):
    store = base / "Desk catalogue"
    folder = base / "Catalogue machines"
    folder.mkdir(mode=0o700)
    source = base / "Catalogue guest.raw"
    sector = boot_sector(base)
    # Use the same 1 MiB BIOS geometry as the headless saved-session test.
    original = sector + bytes(1024 * 1024 - len(sector))
    written = sector * 2 + original[1024:]
    source.write_bytes(original)
    machine = folder / "Lab.fission"
    subprocess.run([launcher, "create", source, machine], check=True, stdout=subprocess.DEVNULL, timeout=120)
    disk = machine / "disk.img"

    def cards(operation, *options):
        return json.loads(subprocess.check_output([launcher, "--json", "cards", operation, store, *options],
                                                  stdin=subprocess.DEVNULL, timeout=45))

    def publish(*options):
        plan = cards("plan", *options)
        return cards("apply", *options, "--approve", plan["digest"])

    cards("init")
    current = publish()
    for scenario in ("cancel", "withdraw", "boot", "library-withdraw", "library-boot"):
        browse = scenario.startswith("library-")
        withdraw = scenario.endswith("withdraw")
        env = dict(os.environ, HOME=str(folder), TMPDIR=str(base), GDK_BACKEND="x11",
                   GIO_USE_VFS="local", DBUS_SESSION_BUS_ADDRESS="disabled:")
        marker = base / "unexpected-launch"
        if withdraw:
            # Record even a short-lived provider launch after withdrawal.
            probe = base / "qemu-system-x86_64"
            probe.write_text('#!/bin/sh\ntouch "${0%/*}/unexpected-launch"\nexit 1\n')
            probe.chmod(0o700)
            env["PATH"] = str(base) + os.pathsep + env["PATH"]
        command = [launcher, "cards", "open", store]
        if not browse:
            command.append(image)
        process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            screen = window(process)
            before_boot(process, base)
            record, = base.glob("fission-ny-*/catalogue")
            expected = (f"{current['revision']}|{current['artifact_sha256']}|500|"
                        "org.anomalous.fission.status|org.anomalous.fission.lifecycle")
            if browse:
                expected += "|browse"
            if record.read_text(encoding="ascii") != expected:
                raise RuntimeError("The window did not receive the reviewed placement.")
            if scenario == "cancel":
                xdo("key", "t", "Escape")
            elif browse:
                browse_library(process, screen, base, machine, mouse=withdraw)
                if withdraw:
                    publish("--withdraw")
                xdo("key", "1")
            else:
                # An explicit image must ignore the library shortcut.
                xdo("key", "l", "o")
            if scenario != "cancel" and scenario != "library-withdraw":
                window(process)
                before_boot(process, base)
                setup, = base.glob("fission-ny-*/setup")
                fields = setup.read_text(encoding="ascii").split("|")
                if browse and (fields[4], fields[10]) != (machine.name, "saved"):
                    raise RuntimeError(f"Expected saved machine setup, got {fields!r}.")
                if fields[3] == "kvm":
                    xdo("key", "a")
                if withdraw:
                    publish("--withdraw")
                xdo("key", "v", "s")
            if withdraw:
                save_dialog("Could not open image")
            elif scenario != "cancel":
                panel = wait_panel(process, base, "running")
                live = window(process)
                if browse:
                    if panel[STORAGE_FIELD] != "saved" or panel[4] != "tcg":
                        raise RuntimeError("The library guest lost its saved disk or software emulation.")
                    # Only the BIOS fixture writes its boot code into sector two.
                    deadline = time.monotonic() + 15
                    while disk.read_bytes() != written:
                        if process.poll() is not None or time.monotonic() >= deadline:
                            raise RuntimeError("The library guest did not write its saved disk.")
                        time.sleep(0.1)
                xdo("key", "p")
                wait_panel(process, base, "paused")
                xdo("key", "q")
                wait_panel(process, base, "paused", "force" if browse else "end")
                click(live, 810, 616)
            out, err = process.communicate(timeout=15)
            if out or process.returncode != int(withdraw) or marker.exists():
                raise RuntimeError(f"Unexpected {scenario} result: {process.returncode}, {out!r}, {err!r}")
            if withdraw:
                if b"registered overview changed" not in err:
                    raise RuntimeError(f"Expected the withdrawal to stop startup, got {err!r}")
                current = publish()
            if disk.read_bytes() != (written if scenario == "library-boot" else original):
                raise RuntimeError(f"Unexpected saved disk contents after {scenario}.")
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
    exercise(app, medium, Path(scratch).resolve())
    print("Verified catalogue cancellation, withdrawal in setup and the library, and both TCG boots.")
