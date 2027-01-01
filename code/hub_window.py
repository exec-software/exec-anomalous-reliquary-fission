# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Translate a native hub selection into a host-owned review."""

from pathlib import Path
import re
import subprocess

import android
from chooser import _dialog, _path, choose_library, show_error
import hub
from library import open_library
from machine import default_firmware
from provider import Refused
from startup import Choice, LibraryView, _display


_ACTIONS = {"review": "Setup", "emulator": "Emulator", "missing": "Missing", "replaced": "Replaced",
            "unavailable": "Unavailable", "busy": "In use", "mac-required": "Mac required"}
_KINDS = {"machine": "Machine", "sdk": "SDK", "reference": "Reference", "raw": "Raw",
          "iso": "ISO", "qcow2": "QCOW2", "": "-"}
_EXPLAIN = {"missing": "Reconnect the drive or add the image from its new location.",
            "replaced": "The source was replaced. Forget this reference and review the new file.",
            "busy": "This machine is in use. Close the other session and refresh.",
            "unavailable": "Check permissions and media format, then refresh."}


def inventory(store):
    # Keep the display snapshot bounded even on SDK build machines.
    return hub.scan(store, android.images()[:128])


def suggestions(item, media, defaults, planner, kvm, dark):
    windows = item.platform == "windows"
    override = {}
    if not defaults.customized and item.platform != "anomalous":
        override = dict(memory="4096" if windows else "2048", cpus="2")
    suggested = defaults.plan(planner, media.kind, kvm, **override)
    firmware = default_firmware(media, media.boot_modes)
    if windows and media.kind == "iso" and "uefi" in media.boot_modes:
        firmware = "uefi"
    choice = Choice("start", str(suggested["memory_mib"]), str(suggested["cpus"]),
                    suggested["accelerator"], 1, dark, "saved" if media.persistent else "temporary",
                    capacity="128" if windows and media.kind == "iso" else "8", firmware=firmware)
    notice = "Using saved defaults." if defaults.customized else ""
    if windows:
        notice = "Windows / No TPM or Secure Boot."
    return suggested, choice, notice


def _visible(rows, category):
    return tuple(row for row in rows if category == "all" or row.platform == category)


def _pages(rows):
    return max(1, (len(rows) + 5) // 6)


def _sdk_device(row):
    return (row.platform == "android" and row.state == "emulator"
            and row.kind == "sdk" and row.entry is None)


def choose(command, scratch, rows, view):
    page = min(view.page, _pages(_visible(rows, view.category)))
    lines = [f"{view.category}|{page}|{int(view.dark)}"]
    for row in rows:
        if not re.fullmatch(r"[a-zA-Z0-9_./ ()+-]{1,42}", row.name):
            raise Refused("Invalid image label.")
        lines.append("|".join((row.platform, row.name, _KINDS[row.kind], _ACTIONS[row.state])))
    reply = _display(command, scratch, ("\n".join(lines),), "hub")
    if reply == b"cancel\n":
        return None
    match = re.fullmatch(rb"(add|refresh|library|review [1-6]|forget [1-6]|deploy [1-6]) "
                         rb"(all|linux|anomalous|windows|android|macos|ios) ([1-9][0-9]?) ([01])\n", reply)
    if not match:
        raise Refused("Invalid development hub selection.")
    view = LibraryView(match[2].decode("ascii"), int(match[3]), match[4] == b"1")
    visible = _visible(rows, view.category)
    if view.page > _pages(visible):
        raise Refused("Unavailable development hub page.")
    action, _, slot = match[1].decode("ascii").partition(" ")
    if not slot:
        return view, action, None
    index = (view.page - 1) * 6 + int(slot) - 1
    if (index >= len(visible) or (action == "forget" and visible[index].entry is None)
            or (action == "deploy" and not _sdk_device(visible[index]))):
        raise Refused("Unavailable development hub image.")
    return view, action, visible[index]


def add_image(store, platform):
    if platform == "all":
        columns = [value for pair in hub.PLATFORMS.items() for value in pair]
        selected = _dialog("--list", "--title=Fission — Choose a platform", "--column=ID",
                           "--column=Platform", "--hide-column=1", "--print-column=1", *columns)
        if selected is None:
            return
        platform = selected.removesuffix(b"\n").decode("ascii")
        if platform not in hub.PLATFORMS:
            raise Refused("Select a known platform.")
    prompt = "Choose a reference for a Mac" if platform in hub.APPLE else "Choose a disk, ISO or machine.fission"
    path = _path(_dialog("--file-selection", "--title=Fission — " + prompt))
    if path is None:
        return
    image = Path(path)
    default = image.parent.stem if image.name == "machine.fission" else image.stem
    default = re.sub(r"[^A-Za-z0-9 ._()+-]", "-", default).lstrip(" -._()+")[:40].strip()
    name = _dialog("--entry", "--title=Fission — Add " + hub.PLATFORMS[platform] + " image",
                   "--text=Name this reference. The original file stays in place.",
                   "--entry-text=" + (default or hub.PLATFORMS[platform]))
    if name is not None:
        hub.add(store, platform, path, name.removesuffix(b"\n").decode("utf-8"))


def _confirm(label, message):
    return _dialog("--question", "--default-cancel", "--no-markup", "--title=Fission — Development hub",
                   "--ok-label=" + label, "--cancel-label=Back", "--text=" + message) == b""


def deploy(row):
    if not _sdk_device(row):
        raise Refused("Choose an installed Android SDK image to install an APK.")
    path = _path(_dialog("--file-selection", "--title=Fission — Choose an APK",
                         "--file-filter=Android packages | *.apk *.APK"))
    if path is None:
        return
    with android.prepare_apk(path) as apk:
        message = ("Install and open this app on a fresh offline device?\n\n"
                   f"Device    {row.name}\n"
                   f"APK    {ascii(apk.name)}\n"
                   f"Size    {apk.size:,} bytes\n"
                   f"SHA-256\n{apk.sha256}\n\n"
                   "The app opens automatically. Closing the emulator discards the app and all device data.")
        if _confirm("Install and open", message):
            android.launch(row.name, apk=apk)


def review(row, dark, setup):
    if row.state == "emulator":
        if _confirm("Start emulator", f"Start {row.name} offline?\n\nThis is a fresh Android device. "
                    "Closing the emulator discards all device data."):
            android.launch(row.name)
    elif row.state == "mac-required":
        feature = "Xcode Simulator or a connected device" if row.platform == "ios" else "Apple Virtualization"
        raise Refused(f"{row.name} is a reference only. {feature} needs a compatible Mac.")
    elif row.state == "review":
        setup(row, dark)
    else:
        raise Refused(_EXPLAIN[row.state])


def present(command, scratch, store, setup):
    view = LibraryView()
    while True:
        selection = choose(command, scratch, inventory(store), view)
        if selection is None:
            return
        view, action, row = selection
        try:
            if action == "add":
                add_image(store, view.category)
            elif action == "forget":
                if _confirm("Forget", f"Forget {row.name}?\n\nThe original file and its data will stay in place."):
                    hub.forget(store, row.entry)
            elif action == "review":
                review(row, view.dark, setup)
            elif action == "deploy":
                deploy(row)
            elif action == "library":
                folder = choose_library()
                if folder is not None:
                    with open_library(Path(folder)) as library:
                        setup(None, view.dark, library, Path(folder))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            show_error(str(exc), title="Development hub")
