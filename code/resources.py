# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""One versioned Dimension resource preference per saved machine."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess

from machine import Machine, preferences_directory
from toolchain import has_tools


@dataclass(frozen=True)
class Defaults:
    version: int = 0
    memory: str = "auto"
    cpus: str = "auto"
    preference: str = "auto"

    @property
    def customized(self):
        return self.memory != "auto"

    def plan(self, planner, kind, kvm, memory=None, cpus=None, accel=None):
        # Omitted fields inherit. An explicit "auto" goes back to Ny's
        # hardware detection or media profile for just that field.
        return planner("plan", kind, self.memory if memory is None else memory,
                       self.cpus if cpus is None else cpus,
                       self.preference if accel is None else accel,
                       "available" if kvm else "unavailable")


def build_preferences(root, sdk, output):
    """Compile one checked program for the source VM or Linux native linker."""
    kit = Path(os.getenv("DIMENSION_ROOT") or root.parent / "exec-anomalous-dimension").resolve()
    source = kit / "code/anomalous.settings/open.ny"
    if not source.is_file() or "pub fn open_portable_settings(" not in source.read_text():
        raise RuntimeError("Set DIMENSION_ROOT to a Dimension SDK with open_portable_settings.")
    if not has_tools(sdk, "nilcompiler"):
        raise RuntimeError("Set NIL_SDK to the directory containing nilcompiler.")
    result = subprocess.run(
        [sdk / "nilcompiler", "--quiet", "--no-bundle", "-I", root / "code", "-o", output,
         root / "code/preferences.ny", source],
        env=dict(os.environ, NIL_STDLIB_PATH=str(sdk / "nilstd")), cwd=output.parent,
        stdin=subprocess.DEVNULL, capture_output=True, timeout=90,
    )
    if result.returncode or not output.is_file():
        detail = (result.stderr or result.stdout)[-2048:].decode(errors="replace")
        raise RuntimeError(f"Could not build the Dimension settings worker. {detail}")


class Resources:
    """The host chooses the store and the operation, never the guest or assistant."""

    def __init__(self, root, sdk, scratch, runtime):
        self.root = root
        self.sdk = sdk
        self.scratch = scratch
        self.worker = [runtime / "preferences.native"] if runtime else None

    def _request(self, folder, action, *args):
        if self.worker is None:
            output = self.scratch / "preferences.nil"
            build_preferences(self.root, self.sdk, output)
            self.worker = [self.sdk / "nilinterpreter", "--no-ai", "--strict-bounds", output, "--"]
        # The final dot denotes the pinned directory itself. No guest
        # descriptor, user-selected path or permission crosses this boundary.
        command = [*self.worker, f"/proc/self/fd/{folder}/.", action, *args]
        result = subprocess.run(command, pass_fds=(folder,), cwd=self.scratch, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=15)
        match = re.fullmatch(rb"ok ([1-9][0-9]{0,18}) (defaults|([1-9][0-9]{1,4}):([1-8]):(auto|tcg))\n",
                             result.stdout)
        if result.returncode or not match or int(match[1]) >= 2 ** 63:
            raise ValueError("Could not read or update machine defaults. Reopen the machine and check its preferences.")
        version = int(match[1])
        if match[2] == b"defaults":
            return Defaults(version)
        if not 64 <= int(match[3]) <= 16384:
            raise ValueError("Invalid saved memory size.")
        return Defaults(version, *(field.decode("ascii") for field in match.groups()[2:]))

    def read(self, media):
        if not isinstance(media, Machine):
            return Defaults()
        with preferences_directory(media) as folder:
            return Defaults() if folder is None else self._request(folder, "read")

    def save(self, machine, current, plan=None, preference="auto"):
        """Write an entire checked plan, or reset to dynamic defaults."""
        if not isinstance(machine, Machine):
            raise ValueError("Choose a saved machine to change defaults.")
        if plan is None and current.version == 0:
            return current
        if plan is None:
            desired = Defaults(current.version + 1)
            value = "defaults"
        else:
            desired = Defaults(current.version + 1, str(plan["memory_mib"]), str(plan["cpus"]), preference)
            value = f"{desired.memory}:{desired.cpus}:{desired.preference}"
        create = current.version == 0
        with preferences_directory(machine, create=create) as folder:
            if folder is None:
                raise ValueError("The machine preferences disappeared. Reopen the machine.")
            saved = self._request(folder, "create" if create else "write", str(current.version), value)
            if saved != desired:
                raise ValueError("Could not confirm the new machine defaults. Reopen the machine.")
            return saved
