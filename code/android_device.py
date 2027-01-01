# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Deployment worker. Executed only in Fission's private emulator namespace."""

import hashlib
import re
import subprocess
import sys
import time


_ADB = "/sdk/platform-tools/adb"
_DEVICE = (_ADB, "-s", "emulator-5554")
_APK = "/run/application.apk"
_APP_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")


class Refusal(Exception):
    pass


def _call(*args, timeout=20):
    # No user command line or shell script enters this interface. Only the
    # fixed private serial can be selected, even during emulator startup.
    return subprocess.run([*_DEVICE, *args], stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=timeout)


def _output(*args, timeout=20):
    reply = _call(*args, timeout=timeout)
    if reply.returncode:
        raise Refusal()
    return reply.stdout.decode("utf-8", errors="strict").strip()


def _packages():
    lines = _output("shell", "pm", "list", "packages", "--user", "0").splitlines()
    if not lines or any(not line.startswith("package:") for line in lines):
        raise Refusal()
    return {line.removeprefix("package:") for line in lines}


def install(digest):
    before = _packages()
    result = _output("install", "--no-incremental", "--streaming", _APK, timeout=120)
    if not result.splitlines() or result.splitlines()[-1] != "Success":
        raise Refusal()
    added = _packages() - before
    if len(added) != 1:
        raise Refusal()
    name = added.pop()
    if len(name) > 255 or not _APP_ID.fullmatch(name):
        raise Refusal()
    # adb shell joins its arguments on the device. Never pass an unchecked
    # package-manager response back through it, even on a disposable guest.
    where = _output("shell", "pm", "path", "--user", "0", name)
    if not re.fullmatch(r"package:/data/app/(?:[A-Za-z0-9_~=.+-]+/){1,2}base\.apk", where):
        raise Refusal()
    path = where.removeprefix("package:")
    if ".." in path or _output("shell", "sha256sum", path, timeout=90).split() != [digest, path]:
        raise Refusal()
    return name


def start(name):
    if len(name) > 255 or not _APP_ID.fullmatch(name):
        raise Refusal()
    # A launcher activity need not be a DEFAULT intent handler. Resolve
    # LAUNCHER first and explicitly start a component of this package.
    intent = ("-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER")
    resolved = _output("shell", "cmd", "package", "resolve-activity", "--brief", "--user", "0",
                       *intent, "-p", name).splitlines()
    if (not resolved or len(resolved[-1]) > 512 or
            not re.fullmatch(re.escape(name) + r"/\.?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", resolved[-1], re.ASCII)):
        raise Refusal()
    result = _output("shell", "am", "start", "--user", "0", "-W", *intent, "-n", resolved[-1], timeout=45)
    lines = result.splitlines()
    components = [line.removeprefix("Activity: ") for line in lines if line.startswith("Activity: ")]
    if (lines.count("Status: ok") != 1 or len(components) != 1
            or not components[0].startswith(name + "/") or components[0] == name + "/"
            or any(line.startswith("Error") for line in lines)):
        raise Refusal()


def _boot(guest, deadline):
    while guest.poll() is None and time.monotonic() < deadline:
        time.sleep(1)
        try:
            if _output("shell", "getprop", "sys.boot_completed", timeout=5) == "1" and guest.poll() is None:
                return
        except (Refusal, subprocess.TimeoutExpired):
            continue
    raise Refusal()


def main(mode, timeout, expected, emulator):
    # All status codes describe phases, never raw Android diagnostics. PID
    # namespace teardown removes the device and its ADB server on every exit.
    phase = 40
    try:
        digest = hashlib.sha256()
        with open(_APK, "rb") as source:
            for block in iter(lambda: source.read(1024**2), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            return phase
        phase = 41
        subprocess.run([_ADB, "start-server"], check=True, timeout=15, stdout=subprocess.DEVNULL)
        guest = subprocess.Popen(emulator, stdout=subprocess.DEVNULL)
        _boot(guest, time.monotonic() + timeout)
        phase = 42
        package = install(expected)
        phase = 43
        start(package)
        if guest.poll() is not None:
            return phase
        print(package, flush=True)
        if mode == "verify":
            return 0
        return guest.wait()
    except (OSError, Refusal, subprocess.SubprocessError, UnicodeError):
        return phase


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4:]))
