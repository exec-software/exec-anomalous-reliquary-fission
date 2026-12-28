# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Recognize the installed NIL SDK without running tools during discovery."""

import os
from pathlib import Path
import shutil


def has_tools(directory, *names):
    # Source units have the same names and a searchable directory passes X_OK.
    return bool(directory) and all(
        (directory / name).is_file() and os.access(directory / name, os.X_OK) for name in names
    )


def planner_sdk(directory):
    return (has_tools(directory, "nilbuild", "nilcompiler", "nilinterpreter")
            and (directory / "nilstd/prelude.ny").is_file())


def sdk_path(root):
    if os.getenv("NIL_SDK"):
        # A bad explicit choice should never silently pick a different version.
        return Path(os.environ["NIL_SDK"]).resolve()
    local = root / ".execute/djinn-runtime/nil-sdk/bin"
    if planner_sdk(local):
        return local.resolve()
    found = shutil.which("nilbuild")
    return Path(found).resolve().parent if found else None
