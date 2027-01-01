#!/usr/bin/env bash
# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# Compile the Lambda surface without modifying any of its dependencies.
set -euo pipefail

fail() { printf 'Fission desktop: %s\n' "$*" >&2; exit 1; }
[[ $# == 1 || ( $# == 2 && ( $2 == --launch || $2 == --package ) ) ]] ||
    fail 'Usage: bash code/desk-build.sh /absolute/empty/output-dir [--launch|--package]'
[[ $1 == /* ]] || fail 'Use an absolute output path.'
out=$1
[[ ! -L $out ]] || fail 'Choose a regular output directory.'
mkdir -p -- "$out"
[[ -z $(find "$out" -mindepth 1 -maxdepth 1 -print -quit) ]] || fail 'The output directory must be empty.'

code=$(cd -- "$(dirname -- "$0")" && pwd -P)
siblings=$(cd -- "$code/../.." && pwd -P)
checkout() {
    [[ -d $1 ]] || fail "Missing $1. Set $2 to its checkout."
    (cd -- "$1" && pwd -P)
}
# A current installed SDK contains the display intrinsics. Keep the old
# separate source build available for users of earlier planner SDKs.
runtime=${NIL_DISPLAY_RUNTIME:-${NIL_SDK:-}}
if [[ -z $runtime ]]; then
    runtime=$siblings/exec-nilf/sdk
    if [[ ! -d $runtime && -d $siblings/exec-nil-framework-display-runtime ]]; then
        runtime=$siblings/exec-nil-framework-display-runtime
    fi
fi
runtime=$(checkout "$runtime" NIL_DISPLAY_RUNTIME)
display=$siblings/exec-nilf-display
if [[ ! -d $display && -d $siblings/exec-nil-framework-display ]]; then
    display=$siblings/exec-nil-framework-display
fi
display=$(checkout "${NIL_DISPLAY_ROOT:-$display}" NIL_DISPLAY_ROOT)
lambda=$(checkout "${LAMBDA_ROOT:-$siblings/exec-lambda}" LAMBDA_ROOT)
kit=$(checkout "${DIMENSION_ROOT:-$siblings/exec-anomalous-dimension}" DIMENSION_ROOT)
tools=$runtime
export NIL_STDLIB_PATH="$runtime/nilstd"
if [[ -d $runtime/build/bin && -f $runtime/nilstd/src/prelude.ny ]]; then
    tools=$runtime/build/bin
    export NIL_STDLIB_PATH="$runtime/nilstd/src"
fi
[[ -f $NIL_STDLIB_PATH/prelude.ny ]] || fail "Missing NIL standard library in $NIL_STDLIB_PATH"
for tool in nilcompiler nilinterpreter; do
    [[ -f $tools/$tool && -x $tools/$tool ]] || fail "Missing display tool: $tools/$tool"
done
provider=$display/build/linux-nested.so
[[ -f $provider ]] || fail "Missing nested display provider: $provider"

sources=(
    "$display"/src/nildisplay/*.matrix
    "$kit"/code/{anomalous.application/open,bridges/lambda}.ny
    "$lambda"/src/lattice/{document,operation}.ny
    "$lambda"/src/host/{manifest,catalogue,permission,surface}.ny
    "$lambda"/src/surface/{layout,scene,chrome,desktop,calendar,monitor,instruments}.ny
    "$lambda"/platform/linux/display.ny
    "$code"/{desk-layout,desk-widgets,desk-storage,desk-setup,desk-catalogue,desk-history,desk-library,desk-hub,desk}.ny
)
if grep -q "^import lambda.host.wiring" "$lambda/src/surface/instruments.ny"; then
    sources+=("$lambda/src/host/wiring.ny" "$lambda/src/surface/peak.ny")
fi
# The saved-layer extension changed the Linux presenter signature.
if grep -q "^pub fn present(.*save_before:" "$lambda/platform/linux/display.ny"; then
    sources+=("$code/desk-present-layers.ny")
else
    sources+=("$code/desk-present.ny")
fi
for source in "${sources[@]}"; do
    [[ -f $source ]] || fail "Missing source: $source"
done

# The Matrix package reads nildisplay.types relative to the provider's
# source root. Both files declare the same book, so the filename matters.
includes=(-I "$code" -I "$display/src")

# Keep compiler intermediates and any diagnostic output in the build tree.
work=$(mktemp -d "$out/.compile.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd -- "$work"
install -m 755 "$provider" "$work/linux-nested.so"
if [[ -f $tools/nilassembler && -x $tools/nilassembler && -f $tools/nillinker && -x $tools/nillinker ]]; then
    "$tools/nilcompiler" --quiet --no-bundle "${includes[@]}" -o "$work/desk.nil" "${sources[@]}"
    "$tools/nilassembler" -o "$work/desk.o" "$work/desk.nil" >/dev/null
    "$tools/nillinker" -o "$work/desk.native" "$work/desk.o" >/dev/null
    mv -- desk.native "$out/"
fi
# Package the licenses from the same resolved roots used for compilation.
if [[ ${2:-} == --package ]]; then
    [[ -f $out/desk.native ]] || fail 'Packaging needs nilassembler and nillinker.'
    install -m 644 "$display/LICENSE" "$out/Display"
    install -m 644 "$runtime/LICENSE" "$out/Runtime"
elif [[ ${2:-} != --launch || ! -e $out/desk.native ]]; then
    "$tools/nilcompiler" --quiet "${includes[@]}" -o "$work/desk" "${sources[@]}"
    mv -- desk "$out/"
fi
mv -- linux-nested.so "$out/"
