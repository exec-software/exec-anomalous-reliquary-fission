#!/usr/bin/env bash
# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# Build and move a private Linux prefix. Leave the desktop and HOME untouched.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
cd -- "$root"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
./code/package.py "$work/build"
prefix="$work/Fission moved"
mv -- "$work/build" "$prefix"
if ./code/package.py "$prefix" >"$work/retry.log" 2>&1; then
    echo 'An existing prefix must never be overwritten.' >&2
    exit 1
fi
grep -q 'Choose a new output directory' "$work/retry.log"
desktop-file-validate "$prefix/share/applications/org.anomalous.fission.desktop"
test -x "$prefix/Fission"
test -s "$prefix/share/icons/hicolor/scalable/apps/org.anomalous.fission.svg"
licenses="$prefix/share/licenses/fission"
cmp "$NIL_SDK/LICENSE" "$licenses/NIL"
cmp "${NIL_DISPLAY_RUNTIME:-$NIL_SDK}/LICENSE" "$licenses/Runtime"
if [[ -n ${NIL_DISPLAY_ROOT:-} ]]; then
    cmp "$NIL_DISPLAY_ROOT/LICENSE" "$licenses/Display"
fi
unset NIL_SDK NIL_STDLIB_PATH LAMBDA_ROOT DIMENSION_ROOT NIL_DISPLAY_ROOT NIL_DISPLAY_RUNTIME
export FISSION_LAUNCHER="$prefix/bin/fission"
export HOME="$work/home" XDG_CACHE_HOME="$work/cache" XDG_CONFIG_HOME="$work/config"
mkdir "$HOME"
export PATH=/usr/bin:/bin
"$FISSION_LAUNCHER" --json status >"$work/status"
grep -q '"native_planner":true' "$work/status"
python3 -I -B tests/catalogue_smoke.py "$prefix"
python3 -I -B tests/catalogue_admission_smoke.py "$prefix"
python3 -I -B -m unittest discover -s tests -p 'test*session.py'
FISSION_TEST_SETUP=1 FISSION_TEST_MEDIA=1 FISSION_TEST_SAVED=1 FISSION_TEST_SNAPSHOT=1 FISSION_TEST_SETTINGS=1 \
    FISSION_TEST_ARCHIVE=1 FISSION_TEST_LIBRARY=1 FISSION_TEST_STORAGE=1 FISSION_TEST_CATALOGUE=1 \
    FISSION_TEST_HISTORY=1 tests/desk-smoke.sh
