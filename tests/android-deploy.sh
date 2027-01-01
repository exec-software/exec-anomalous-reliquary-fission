#!/usr/bin/env bash
# Copyright (C) MMVIII - MMXXVII Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
# Opt in to a cold boot of the local SDK image and a fresh signed fixture.
set -euo pipefail
umask 077
[[ $# == 1 ]] || { echo 'Usage: tests/android-deploy.sh SDK_IMAGE_ID' >&2; exit 2; }
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
launcher=${FISSION_LAUNCHER:-$root/fission}
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET XAUTHORITY ADB_SERVER_SOCKET ANDROID_SERIAL
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
export HOME="$work/home" TMPDIR="$work/tmp"
mkdir -m 700 "$HOME" "$TMPDIR" "$work/device"
"$root/tests/android-demo/build.sh" "$work/signed"
export HOME="$work/device"
python3 -I -B - "$launcher" "$1" "$work/signed/Fission-Demo.apk" <<'PY'
import hashlib
import json
from pathlib import Path
import subprocess
import sys

launcher, image, path = sys.argv[1:]
apk = Path(path)
original = apk.read_bytes()
digest = hashlib.sha256(original).hexdigest()
command = [launcher, "--json", "android", "verify", image, "--disposable", "--apk", path, "--apk-sha256"]
refused = subprocess.run([*command, "0" * 64], capture_output=True, timeout=15)
if refused.returncode == 0 or refused.stdout or b"does not match" not in refused.stderr:
    raise RuntimeError("Mismatched APK digest did not stop before boot.")
result = subprocess.run([*command, digest], stdout=subprocess.PIPE, check=True, timeout=650)
expected = dict(event="android", image=image, result="app_started", package="org.anomalous.fission.demo",
                apk_bytes=len(original), apk_sha256=digest)
if json.loads(result.stdout) != expected:
    raise RuntimeError("Unexpected Android application result.")
if apk.read_bytes() != original or any(Path.home().iterdir()):
    raise RuntimeError("Deployment changed the original APK or left device data.")
print("Confirmed a fresh launch of", expected["package"], "on", image, digest)
PY
