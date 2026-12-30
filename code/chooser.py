# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Linux file selection for the setup screen. Choosing an image never boots it."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess


def _dialog(*args: str) -> bytes | None:
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        raise RuntimeError("Fission needs a graphical display to show this dialog.")
    executable = shutil.which("zenity")
    if not executable:
        raise RuntimeError("Install Zenity to use Fission's graphical dialogs.")
    try:
        reply = subprocess.run(
            [executable, *args], stdin=subprocess.DEVNULL, capture_output=True, check=False,
        )
    except (OSError, ValueError):
        raise RuntimeError("Fission could not start Zenity.") from None

    # GTK also exits 1 when the configured display is unreachable. A normal
    # cancellation may still have unrelated GTK and rendering warnings on stderr.
    if reply.returncode == 1 and not reply.stdout:
        if b"open display" in reply.stderr.lower():
            raise RuntimeError("Zenity could not open the graphical display.")
        return None
    if reply.returncode:
        raise RuntimeError("Zenity could not complete the dialog.")
    return reply.stdout


def choose_image() -> str | None:
    """Return one local filename for setup, or None if the operator cancels."""
    output = _dialog(
        "--file-selection", "--title=Fission — Choose an image for setup",
        "--file-filter=Images, machines, snapshots and archives | *.img *.iso *.raw *.qcow2 *.IMG *.ISO *.RAW *.QCOW2 "
        "machine.fission snapshot.fission *.fission-archive *.FISSION-ARCHIVE",
        "--file-filter=All Files | *",
    )
    return _path(output)


def choose_library() -> str | None:
    output = _dialog("--file-selection", "--directory", "--title=Fission — Open machine library")
    return _path(output, directory=True)


def confirm_library_item(label: str, name: str) -> bool:
    """Confirm a visually ambiguous label using the exact, escaped basename."""
    return _dialog("--question", "--title=Fission — Check library name", "--default-cancel", "--no-markup",
                   "--ok-label=Review", "--cancel-label=Back",
                   "--text=Several items look alike in the library. Review this one?\n\n" +
                   label + "\n\nFull filename\n" + ascii(name)) == b""


def choose_machine(directory=None) -> str | None:
    """Choose a name for a new directory. Existing machines are never replaced."""
    default = Path("New machine.fission")
    if directory is not None:
        default = Path(directory).absolute() / default
    output = _dialog("--file-selection", "--save", "--title=Fission — Save a new machine",
                     "--filename=" + str(default))
    path = _path(output)
    if path is None or path.endswith(".fission"):
        return path
    return path + ".fission"


def choose_copy(source, *, restoring: bool) -> str | None:
    """Recover removable archives under Home by default. Keep local copies beside their source."""
    path = Path(source).absolute()
    suffix = ".fission" if restoring else ".fission-snapshot"
    marker = "snapshot.fission" if restoring else "machine.fission"
    if path.name == marker and path.parent.suffix == (".fission-snapshot" if restoring else ".fission"):
        path = path.parent
    title = "Restore a new machine" if restoring else "Save a snapshot"
    folder = Path.home() if restoring and path.suffix.lower() == ".fission-archive" else path.parent
    default = folder / (path.stem + (" recovered" if restoring else " backup") + suffix)
    output = _dialog("--file-selection", "--save", "--title=Fission — " + title, "--filename=" + str(default))
    selected = _path(output)
    if selected is None or selected.endswith(suffix):
        return selected
    return selected + suffix


def choose_archive(source) -> str | None:
    path = Path(source).absolute()
    if ((path.name == "machine.fission" and path.parent.suffix == ".fission") or
            (path.name == "snapshot.fission" and path.parent.suffix == ".fission-snapshot")):
        path = path.parent
    suffix = ".fission-archive"
    selected = _path(_dialog("--file-selection", "--save", "--title=Fission — Save a portable archive",
                             "--filename=" + str(path.with_suffix(suffix))))
    if selected is None or selected.lower().endswith(suffix):
        return selected
    return selected + suffix


def confirm_shared_archive(destination) -> bool:
    """Ask separately for each readable destination, before writing any disk data."""
    name = "".join(c if c.isprintable() else "\uFFFD" for c in os.fsdecode(destination))
    reply = _dialog("--question", "--title=Fission — Shared storage", "--default-cancel", "--no-markup",
                    "--ok-label=Save unencrypted copy", "--cancel-label=Cancel",
                    "--text=Save an unencrypted copy of the entire disk and any saved UEFI settings?\n\n" + name +
                    "\n\nThis drive cannot keep the file private. Other users may be able to read it. "
                    "Continue only if you trust this drive.")
    return reply == b""


@contextmanager
def disk_progress(message):
    """Keep a visible activity indicator while the host copies or checks a disk."""
    executable = shutil.which("zenity")
    if not executable:
        raise RuntimeError("Install Zenity to show disk progress.")
    with subprocess.Popen([executable, "--progress", "--pulsate", "--no-cancel", "--auto-close",
                           "--title=Fission — Disk operation", "--text=" + message],
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as dialog:
        try:
            yield
        finally:
            dialog.stdin.close()
            try:
                dialog.wait(timeout=3)
            except subprocess.TimeoutExpired:
                dialog.kill()


def choose_installer() -> str | None:
    return _path(_dialog("--file-selection", "--title=Fission — Attach installer for this boot",
                         "--file-filter=Bootable installer | *.iso *.ISO", "--file-filter=All Files | *"))


def _path(output: bytes | None, *, directory=False) -> str | None:
    if output is None:
        return None
    # Discard only Zenity's record terminator. Spaces are part of the filename.
    path = output.removesuffix(b"\n")
    if (not path.startswith(b"/") or path.startswith(b"//") or (not directory and path.endswith(b"/"))
            or any(c in path for c in b"\r\n\0")):
        if directory:
            raise RuntimeError("Zenity did not return a single local folder.")
        raise RuntimeError("Zenity did not return a single local image path.")
    return os.fsdecode(path)


def show_error(message: str, *, title="Could not open image") -> None:
    """Present diagnostic text literally, even if it contains markup or options."""
    _dialog("--error", "--title=Fission — " + title, "--no-markup",
            "--text=" + message.replace("\0", "\uFFFD"))
