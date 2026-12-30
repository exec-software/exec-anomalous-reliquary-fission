# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Install from a generated ISO through GTK and Lambda on a private display."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from startup_smoke import before_boot, click, wait_panel, window, xdo
from test_saved_session import boot_sector, installer


STORAGE_FIELD = 12  # Preview state and caption follow the storage mode.


@contextmanager
def graphical(launcher, image, base):
    home = base / "private"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), TMPDIR=str(base), GIO_USE_VFS="local",
               DBUS_SESSION_BUS_ADDRESS="disabled:", GDK_BACKEND="x11", XDG_STATE_HOME=str(base / "state"))
    process = subprocess.Popen([launcher, "open", image], cwd=home, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE)
    try:
        yield process
        if process.wait(timeout=12) or process.stdout.read():
            raise RuntimeError("Unexpected output or exit from the saved guest.")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()


def focus_dialog(title):
    # The previous dialog can disappear during XGetProperty. Repeat only
    # discovery and focus, never a keypress that could confirm a choice.
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            dialog = xdo("search", "--onlyvisible", "--name", title)
            time.sleep(0.5)
            if not dialog.isdigit() or xdo("search", "--onlyvisible", "--name", title) != dialog:
                continue
            xdo("windowfocus", dialog)
            return
        except subprocess.CalledProcessError:
            time.sleep(0.1)
    raise RuntimeError(f"Expected a visible Zenity dialog matching {title!r}.")


def exercise(launcher, base):
    sector = boot_sector(base)
    source = base / "Fission Installer.iso"
    source.write_bytes(installer(sector))
    destination = base / "private/Lab Guest.fission"
    with graphical(launcher, source, base) as desk:
        screen = window(desk)
        xdo("key", "k", "bracketleft", "v", "c", "d")
        before_boot(desk, base)
        click(screen, 810, 652)
        focus_dialog("Save a new machine")
        xdo("key", "Escape")
        window(desk)
        snapshot, = base.glob("fission-ny-*/setup")
        fields = snapshot.read_text(encoding="ascii").split("|")
        if fields[10:] != ["create", "4", "-", "-", "-", "-", "1", "bios", "bios"] or destination.exists():
            raise RuntimeError("Cancelling the save lost settings or published a machine.")
        before_boot(desk, base)
        xdo("key", "s")
        focus_dialog("Save a new machine")
        xdo("key", "ctrl+a")
        xdo("type", "--delay", "20", "Lab Guest")
        time.sleep(0.35)
        xdo("key", "Return")
        panel = wait_panel(desk, base, "running")
        disk = destination / "disk.img"
        if panel[STORAGE_FIELD] != "saved" or disk.stat().st_size != 4 * 1024**3:
            raise RuntimeError("Wrong capacity or storage mode after confirmation.")
        screen = window(desk)
        with disk.open("rb") as stream:
            if stream.read(1024) != sector * 2:
                raise RuntimeError("The installer did not write the disk.")
        busy = subprocess.run([launcher, "inspect", destination], capture_output=True, timeout=10)
        if busy.returncode != 1 or b"already in use" not in busy.stderr:
            raise RuntimeError("The running machine was not locked.")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        click(screen, 810, 616)
        if "Power request sent" not in wait_panel(desk, base, "running")[8]:
            raise RuntimeError("Guest ignored ACPI but the host did not retain control.")
        xdo("key", "q")
        wait_panel(desk, base, "running", "end")
        xdo("key", "f")
        wait_panel(desk, base, "running", "force")
        click(screen, 810, 616)
    if source.read_bytes() != installer(sector):
        raise RuntimeError("Installation changed the CD.")
    source.unlink()
    with graphical(launcher, destination / "machine.fission", base) as desk:
        window(desk)
        snapshot, = base.glob("fission-ny-*/setup")
        fields = snapshot.read_text(encoding="ascii").split("|")
        if (fields[1:3] != ["512", "2"] or fields[8] != "1" or fields[12] != "-"
                or fields[17:] != ["bios", "both"]):
            raise RuntimeError("Reopening should retain resources and forget console visibility and installer.")
        xdo("key", "v", "s")
        if wait_panel(desk, base, "running")[STORAGE_FIELD] != "saved":
            raise RuntimeError("Reopen lost the saved disk.")
        screen = window(desk)
        xdo("key", "p")
        wait_panel(desk, base, "paused")
        xdo("key", "q")
        wait_panel(desk, base, "paused", "force")
        click(screen, 810, 616)
    if list(base.glob("fission-*")):
        raise RuntimeError("Saved machine left guest scratch behind.")
    print("Saved and reopened a machine. Confirmed disk writes, lock, ACPI request and operator force.")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
