# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Operator-only, pre-boot review. The picker and display never receive a guest."""

import os
from pathlib import Path
import re
import subprocess
from typing import NamedTuple

from admission import build_admission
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


def parse_setup(reply):
    if reply == b"cancel\n":
        return None
    match = re.fullmatch(rb"(start|choose) (64|128|256|512|1024|2048|4096) ([1-4]) (kvm|tcg) ([01]) ([01])\n",
                         reply)
    if match is None:
        raise Refused("The setup window did not confirm a valid machine.")
    action, memory, cores, engine, console, dark = (v.decode("ascii") for v in match.groups())
    return Choice(action, memory, cores, engine, console == "1", dark == "1")


def review_machine(command, scratch, image, media, plan, kvm, assistant, previous=None):
    size = media.size
    if size >= 1024 ** 3:
        amount = f"{size / 1024 ** 3:.1f} GiB"
    elif size >= 1024 ** 2:
        amount = f"{size / 1024 ** 2:.1f} MiB"
    else:
        amount = f"{size / 1024:.1f} KiB"
    fields = (plan["profile"], previous.memory if previous else plan["memory_mib"],
              previous.cores if previous else plan["cpus"], previous.engine if previous else plan["accelerator"],
              image_label(image), amount, int(kvm), int(assistant),
              int(previous.console if previous else True), int(previous.dark if previous else False))
    path = scratch / "setup"
    path.write_text("|".join(map(str, fields)), encoding="ascii")
    try:
        # The setup window has no request pipe, model or inherited media.
        # No user decision has a timeout. Accept exactly one clean final reply.
        display = subprocess.run([*command, path, "--setup"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, env=dict(os.environ, SDL_APP_NAME="Fission"))
        if display.returncode:
            raise Refused("Fission could not open the machine settings.")
        return parse_setup(display.stdout)
    finally:
        path.unlink(missing_ok=True)
