#!/usr/bin/env bash
# Copyright (C) MMVIII - MMXXVII Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
set -euo pipefail
umask 077
[[ $# == 1 ]] || { echo "Usage: $0 OUTPUT_DIRECTORY" >&2; exit 2; }
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
sdk=$(realpath -- "${ANDROID_HOME:-$HOME/Android/Sdk}")
tools=$sdk/build-tools/${BUILD_TOOLS:-36.0.0}
platform=$sdk/platforms/${ANDROID_PLATFORM:-android-36.1}/android.jar
out=$(realpath -m -- "$1")
case "$out/" in
    "$(realpath "$here/../..")/"*) echo 'Build the fixture outside the checkout.' >&2; exit 2 ;;
esac
apk="$out/Fission-Demo.apk"
[[ ! -e $apk && ! -L $apk ]] || { echo 'Choose an unused output directory.' >&2; exit 2; }
mkdir -p -- "$out"
work=$(mktemp -d "$out/.build.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir classes
"$tools/aapt2" link -o base.apk --manifest "$here/AndroidManifest.xml" -I "$platform"
javac --release 8 -Xlint:-options -classpath "$platform" -d classes "$here/MainActivity.java"
"$tools/d8" --min-api 30 --lib "$platform" --output . classes/org/anomalous/fission/demo/*.class
zip -q -0 base.apk classes.dex
"$tools/zipalign" -f 4 base.apk aligned.apk

# Each run creates its own short-lived signing identity. No personal or
# shared keystore is read. The temporary directory also holds the v4 sidecar.
export DEMO_PASS
DEMO_PASS=$(openssl rand -hex 24)
keytool -genkeypair -keystore demo.p12 -alias demo -storepass:env DEMO_PASS \
    -keyalg RSA -keysize 2048 -validity 2 -dname 'CN=Temporary Fission Demo'
"$tools/apksigner" sign --ks demo.p12 --ks-pass env:DEMO_PASS --out signed.apk aligned.apk
unset DEMO_PASS
"$tools/apksigner" verify signed.apk
"$tools/zipalign" -c 4 signed.apk
ln -- signed.apk "$apk"
printf '%s\n' "$apk"
