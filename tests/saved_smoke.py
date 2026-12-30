# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Install from a generated ISO through GTK and Lambda on a private display."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from startup_smoke import before_boot, click, wait_panel, window, xdo
from test_saved_session import boot_sector, installer, qcow_sectors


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


def save_as(name):
    xdo("key", "s")
    focus_dialog("Save a new machine")
    xdo("key", "ctrl+a")
    xdo("type", "--delay", "20", name)
    time.sleep(0.35)
    xdo("key", "Return")


def attach_and_eject(desk, base, source):
    def review(name, modes):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and desk.poll() is None:
            try:
                for record in base.glob("fission-ny-*/setup"):
                    fields = record.read_text(encoding="ascii").split("|")
                    if fields[12:13] == [name] and fields[17:] == ["bios", modes]:
                        screen = window(desk)
                        before_boot(desk, base)
                        return screen
            except FileNotFoundError:
                pass
            time.sleep(0.1)
        raise RuntimeError(f"Setup did not show the expected installer {name!r}.")

    xdo("key", "i")
    focus_dialog("Attach installer for this boot")
    # This private home contains only folders and our one matching ISO.
    # Choose its row directly so GTK cannot complete a partly typed path.
    xdo("key", "alt+Home")
    time.sleep(0.5)
    xdo("key", "End", "Return")
    screen = review(source.name, "bios")
    click(screen, 460, 652)  # Eject ISO
    review("-", "both")


def exercise(launcher, base, *, qcow2=False):
    sector = boot_sector(base)
    source = (base / "private" if qcow2 else base) / "Fission Installer.iso"
    source.parent.mkdir(exist_ok=True)
    source.write_bytes(installer(sector))
    name = "VirtIO Guest" if qcow2 else "Lab Guest"
    destination = base / "private" / (name + ".fission")
    profile = "lambda" if qcow2 else "anomalous"
    with graphical(launcher, source, base) as desk:
        screen = window(desk)
        xdo("key", "k")
        if qcow2:
            xdo("key", "q")
        xdo("key", "bracketleft", "v", "c", "d")
        before_boot(desk, base)
        click(screen, 810, 652)
        focus_dialog("Save a new machine")
        xdo("key", "Escape")
        window(desk)
        snapshot, = base.glob("fission-ny-*/setup")
        fields = snapshot.read_text(encoding="ascii").split("|")
        expected = ["create", "4", "-", "-", "-", "-", "1", "bios", "bios"]
        if qcow2:
            expected.append("qcow2")
        if fields[10:] != expected or destination.exists():
            raise RuntimeError("Cancelling the save lost settings or published a machine.")
        before_boot(desk, base)
        save_as(name)
        panel = wait_panel(desk, base, "running")
        disk = destination / ("disk.qcow2" if qcow2 else "disk.img")
        if panel[STORAGE_FIELD] != "saved" or panel[1] != profile:
            raise RuntimeError("Wrong profile or storage mode after confirmation.")
        with disk.open("rb") as stream:
            capacity = disk.stat().st_size
            if qcow2:
                stream.seek(24)
                capacity = int.from_bytes(stream.read(8), "big")
            if capacity != 4 * 1024**3:
                raise RuntimeError("Wrong virtual disk capacity after confirmation.")
        screen = window(desk)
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
    if qcow2:
        installed = qcow_sectors(disk, base)
    else:
        with disk.open("rb") as stream:
            installed = stream.read(1024)
        source.unlink()
    if installed != sector * 2:
        raise RuntimeError("The installer did not write the disk.")
    with graphical(launcher, destination / "machine.fission", base) as desk:
        window(desk)
        snapshot, = base.glob("fission-ny-*/setup")
        fields = snapshot.read_text(encoding="ascii").split("|")
        if (fields[:3] != [profile, "512", "2"] or fields[8] != "1" or fields[12] != "-"
                or fields[17:] != ["bios", "both"]):
            raise RuntimeError("Reopening should retain resources and forget console visibility and installer.")
        if qcow2:
            attach_and_eject(desk, base, source)
            source.unlink()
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
    print(f"Installed and reopened {disk.name}. Confirmed disk writes, lock, ACPI request and operator force.")


def finish_guest(desk, *, optical):
    # Inspect the running child independently of what the setup record said.
    children = Path(f"/proc/{desk.pid}/task/{desk.pid}/children").read_text().split()
    guest, = [Path("/proc") / pid for pid in children
              if (Path("/proc") / pid / "exe").resolve().name == "qemu-system-x86_64"]
    command = (guest / "cmdline").read_bytes()
    if b"format=qcow2,if=virtio" not in command or (b"media=cdrom" in command) != optical:
        raise RuntimeError("The running guest has the wrong disk or CD attachment.")
    # The fixture powers off only after Enter. The firmware can consume an
    # early keystroke, so repeat it only while this QEMU still owns a window.
    console = xdo("search", "--onlyvisible", "--name", "Fission - Lambda disk")
    deadline = time.monotonic() + 15
    while guest.exists() and time.monotonic() < deadline:
        try:
            xdo("windowfocus", "--sync", console, "key", "Return")
        except subprocess.CalledProcessError:
            break  # The guest may have already closed its window.
        time.sleep(0.5)


def review_after_install(launcher, base):
    sector = boot_sector(base, review=True)
    source = base / "Finish.iso"
    source.write_bytes(installer(sector))
    source.chmod(0o400)
    name = "Finished"
    destination = base / "private" / (name + ".fission")
    disk = destination / "disk.qcow2"
    with graphical(launcher, source, base) as desk:
        window(desk)
        xdo("key", "k", "q", "bracketleft", "c", "d", "t")
        save_as(name)
        first = wait_panel(desk, base, "running")
        finish_guest(desk, optical=True)
        window(desk)
        before_boot(desk, base)
        setup, = base.glob("fission-ny-*/setup")
        fields = setup.read_text(encoding="ascii").split("|")
        if (fields[:4] != first[1:5] or fields[4] != destination.name or fields[8:11] != ["1", "1", "saved"]
                or fields[12:14] != ["-", "ISO detached. Review the disk before starting."]
                or fields[17:] != ["bios", "both"]):
            raise RuntimeError(f"Expected disk-only review after guest exit, saw {fields}")
        busy = subprocess.run([launcher, "inspect", destination], capture_output=True, timeout=10)
        if busy.returncode != 1 or b"already in use" not in busy.stderr:
            raise RuntimeError("The machine was unlocked during disk review.")
        if source.read_bytes() != installer(sector) or qcow_sectors(disk, base, count=3) != sector * 2 + bytes(512):
            raise RuntimeError("Expected an unchanged installer and only the two installed sectors.")
        source.unlink()
        before_boot(desk, base)
        xdo("key", "s")
        second = wait_panel(desk, base, "running")
        if second[10] == first[10] or second[1:5] != first[1:5] or second[STORAGE_FIELD] != "saved":
            raise RuntimeError("Expected a new guest with the saved resources.")
        finish_guest(desk, optical=False)
    if qcow_sectors(disk, base, count=3) != sector * 3 or list(base.glob("fission-*")):
        raise RuntimeError("Missing the disk boot marker or the guest left scratch behind.")
    print("Guest exited to locked setup. Started a fresh guest without the ISO and confirmed disk readback.")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
    if shutil.which("qemu-img"):
        exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), qcow2=True)
        review_after_install(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
    else:
        print("Skipped the optional qcow2 desktop installation check. Install qemu-img to run it.")
