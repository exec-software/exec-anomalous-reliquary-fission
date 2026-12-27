# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Operator-only, pre-boot review. The picker and display never receive a guest."""

import os
from pathlib import Path
import re
import subprocess
from typing import NamedTuple

from admission import build_admission
from machine import Snapshot
from provider import Refused


def desktop_commands(root, sdk, scratch, runtime):
    declaration = root / "code/fission.nildata"
    if runtime is None:
        bundle = scratch / "display"
        worker = build_admission(root, sdk, scratch)
        subprocess.run(["bash", root / "code/desk-build.sh", bundle, "--launch"],
                       check=True, timeout=120, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        binary = bundle / "desk.native"
        command = [binary] if binary.is_file() else [bundle / "desk", "--memory-mode=safe", "--"]
    else:
        bundle = runtime
        command = [bundle / "desk.native"]
        worker = [bundle / "approval.native", declaration]
        for path in (command[0], worker[0], bundle / "linux-nested.so", declaration):
            access = os.X_OK if path in (command[0], worker[0]) else os.R_OK
            if not path.is_file() or not os.access(path, access):
                raise Refused(f"Incomplete Fission installation. Check {path.name}.")
    return command + [bundle / "linux-nested.so", declaration], worker


def image_label(image):
    # Render only a short literal label. Keep delimiters, line breaks and
    # directional controls out of the Ny snapshot and the host's UI.
    name = re.sub(r"[^ -~]|[|]", "?", Path(image).name)
    return name if len(name) <= 42 else name[:23] + "..." + name[-16:]


class Choice(NamedTuple):
    action: str
    memory: str
    cores: str
    engine: str
    console: bool
    dark: bool
    storage: str = "temporary"
    capacity: str = "8"
    remember: bool = False


def parse_setup(reply):
    if reply == b"cancel\n":
        return None
    match = re.fullmatch(rb"(start|choose|cdrom|snapshot|check|restore|save|reset) ([1-9][0-9]{1,3}) "
                         rb"([1-4]) (kvm|tcg) ([01]) ([01]) (temporary|create|saved|snapshot) (1|2|4|8|16|32)( remember)?\n",
                         reply)
    if (not match or not 64 <= int(match[2]) <= 4096
            or (match[9] and match[7] != b"create")):
        raise Refused("The setup window did not confirm a valid machine.")
    action, memory, cores, engine, console, dark, storage, capacity = (v.decode("ascii") for v in match.groups()[:8])
    return Choice(action, memory, cores, engine, console == "1", dark == "1", storage, capacity, bool(match[9]))


def review_machine(command, scratch, image, media, plan, kvm, assistant, previous=None, *, cdrom=None, notice=""):
    size = media.size
    if size >= 1024 ** 3:
        amount = f"{size / 1024 ** 3:.1f} GiB"
    elif size >= 1024 ** 2:
        amount = f"{size / 1024 ** 2:.1f} MiB"
    else:
        amount = f"{size / 1024:.1f} KiB"
    label = Path(image)
    snapshot = isinstance(media, Snapshot)
    storage = "snapshot" if snapshot else "saved" if getattr(media, "persistent", False) else "temporary"
    digest = media.digest if snapshot else ""
    if ((storage == "saved" and label.name == "machine.fission" and label.parent.suffix == ".fission")
            or (snapshot and label.name == "snapshot.fission" and label.parent.suffix == ".fission-snapshot")):
        label = label.parent
    # A dismissed picker retains the edits returned by the previous
    # window. Its original "saved" notice may no longer describe them.
    if storage == "saved" and previous and notice != "Snapshot saved.":
        baseline = (str(plan["memory_mib"]), str(plan["cpus"]), plan["accelerator"])
        if (previous.memory, previous.cores, previous.engine) != baseline:
            notice = "Changes apply once unless you save defaults."
    fields = (plan["profile"], previous.memory if previous else plan["memory_mib"],
              previous.cores if previous else plan["cpus"], previous.engine if previous else plan["accelerator"],
              image_label(label), amount, int(kvm), int(assistant),
              int(previous.console if previous else True), int(previous.dark if previous else False),
              previous.storage if previous else storage, previous.capacity if previous else "8",
              image_label(cdrom) if cdrom is not None else "-", notice or "-",
              digest[:32] or "-", digest[32:] or "-", int(bool(previous and previous.remember)))
    path = scratch / "setup"
    path.write_text("|".join(map(str, fields)), encoding="ascii")
    try:
        # The setup window has no request pipe, model or inherited media.
        # No user decision has a timeout. Accept exactly one clean final reply.
        display = subprocess.run([*command, path, "--setup"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, env=dict(os.environ, SDL_APP_NAME="Fission"))
        if display.returncode:
            raise Refused("Fission could not open the machine settings.")
        choice = parse_setup(display.stdout)
        actions = {
            "temporary": {"choose", "start"},
            "saved": {"choose", "start", "snapshot", "save", "reset"},
            "snapshot": {"choose", "check", "restore"},
        }[storage]
        if storage == "saved" and media.kind == "raw":
            actions.add("cdrom")
        modes = ("temporary", "create") if storage == "temporary" else (storage,)
        if choice and (choice.storage not in modes or choice.action not in actions):
            raise Refused("The settings response does not match the selected storage.")
        return choice
    finally:
        path.unlink(missing_ok=True)
