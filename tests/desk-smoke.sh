#!/usr/bin/env bash
# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# Optional Linux test. Use the same SDK and checkouts as "fission desk".
# Set XVFB to its executable if Xvfb isn't on PATH. No live X session is used.
set -euo pipefail
umask 077
[[ $# -le 1 ]] || { echo "Usage: $0 [IMAGE]" >&2; exit 2; }
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET XAUTHORITY SDL_WINDOWID ND_CAPTURE_PNG
export SDL_VIDEODRIVER=x11 SDL_APP_NAME=Fission
export XVFB="${XVFB:-Xvfb}"
for tool in "$XVFB" xauth xdotool python3 qemu-system-x86_64; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
launcher=${FISSION_LAUNCHER:-"$root/fission"}
work=$(mktemp -d)
export XDG_CONFIG_HOME="$work/config" XDG_CACHE_HOME="$work/cache" XDG_DATA_HOME="$work/data"
export GSETTINGS_BACKEND=memory GTK_A11Y=none GSK_RENDERER=cairo
xpid=
cleanup() {
    if [[ -n $xpid ]]; then
        kill "$xpid" 2>/dev/null || true
        wait "$xpid" 2>/dev/null || true
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
if [[ $# == 0 || ${FISSION_TEST_REPORTS:-0} == 1 ]]; then
    # Serial report fixtures always start from this throwaway BIOS disk.
    as --32 "$root/tests/guest.s" -o "$work/guest.o"
    ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o "$work/guest.img" "$work/guest.o"
    truncate -s 1M "$work/guest.img"
    cp -- "$work/guest.img" "$work/original.img"
fi
image=${1:-"$work/guest.img"}

# Load a private cookie before letting Xvfb pick an unused display number.
export XDG_RUNTIME_DIR="$work" XAUTHORITY="$work/authority"
touch "$XAUTHORITY"
cookie=$(python3 -I -B -c 'import secrets; print(secrets.token_hex(16))')
xauth add :0 . "$cookie"
"$XVFB" -displayfd 3 -screen 0 1600x1000x24 -nolisten tcp -noreset -auth "$XAUTHORITY" \
    3>"$work/display" >"$work/xlog" 2>&1 &
xpid=$!
for ((i=0; i<100; i++)); do
    if [[ -s $work/display ]]; then break; fi
    kill -0 "$xpid" 2>/dev/null || break
    sleep 0.05
done
number=$(cat "$work/display")
[[ $number =~ ^[0-9]+$ ]] && kill -0 "$xpid" 2>/dev/null || {
    cat "$work/xlog" >&2
    echo "Private Xvfb failed to start" >&2
    exit 1
}
export DISPLAY=":$number"
xauth add "$DISPLAY" . "$cookie"

if [[ -n ${FISSION_LAMBDA_WATCHER:-} ]]; then
    command -v zenity >/dev/null || { echo 'Missing zenity' >&2; exit 1; }
    python3 -I -B "$root/tests/reactor_smoke.py" "$launcher" "$FISSION_LAMBDA_WATCHER" "$work"
fi

if [[ ${FISSION_TEST_HISTORY:-0} == 1 ]]; then
    python3 -I -B "$root/tests/history_smoke.py" "$launcher" "$image" "$work"
fi

if [[ ${FISSION_TEST_REPORTS:-0} == 1 ]]; then
    python3 -I -B "$root/tests/report_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_PREVIEW:-0} == 1 || ${FISSION_TEST_STREAM:-0} == 1 ||
      ${FISSION_TEST_ISO_LIBRARY:-0} == 1 || ${FISSION_TEST_LIBRARY_ATTACH:-0} == 1 ]]; then
    # Always use a known VGA pattern, even when the main test was given an image.
    as --32 "$root/tests/preview_guest.s" -o "$work/preview.o"
    ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o "$work/preview.img" "$work/preview.o"
    truncate -s 1M "$work/preview.img"
    cp -- "$work/preview.img" "$work/preview-original.img"
fi

if [[ ${FISSION_TEST_PREVIEW:-0} == 1 ]]; then
    python3 -I -B "$root/tests/preview_smoke.py" "$launcher" "$work"
    cmp "$work/preview-original.img" "$work/preview.img"
fi

if [[ ${FISSION_TEST_STREAM:-0} == 1 ]]; then
    python3 -I -B "$root/tests/stream_smoke.py" "$launcher" "$work"
    cmp "$work/preview-original.img" "$work/preview.img"
fi

if [[ ${FISSION_TEST_TYPING:-0} == 1 || ${FISSION_TEST_PHYSICAL_KEYS:-0} == 1 ||
      ${FISSION_TEST_AGENT_KEYS:-0} == 1 ]]; then
    as --32 "$root/tests/typing_guest.s" -o "$work/typing.o"
    ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o "$work/typing.img" "$work/typing.o"
    truncate -s 1M "$work/typing.img"
    cp -- "$work/typing.img" "$work/typing-original.img"
fi

if [[ ${FISSION_TEST_AGENT_KEYS:-0} == 1 ]]; then
    python3 -I -B "$root/tests/agent_keys_smoke.py" "$launcher" "$work"
    cmp "$work/typing-original.img" "$work/typing.img"
fi

if [[ ${FISSION_TEST_TYPING:-0} == 1 ]]; then
    python3 -I -B "$root/tests/typing_smoke.py" "$launcher" "$work"
    cmp "$work/typing-original.img" "$work/typing.img"
fi

if [[ ${FISSION_TEST_PHYSICAL_KEYS:-0} == 1 || ${FISSION_TEST_ALTGR:-0} == 1 ||
      ${FISSION_TEST_COMPOSE:-0} == 1 || ${FISSION_TEST_COMPOSE:-0} == stream ]]; then
    for tool in setxkbmap xkbcomp; do
        command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
    done
fi

if [[ ${FISSION_TEST_PHYSICAL_KEYS:-0} == 1 ]]; then
    python3 -I -B "$root/tests/physical_keys_smoke.py" "$launcher" "$work"
    cmp "$work/typing-original.img" "$work/typing.img"
fi

if [[ ${FISSION_TEST_ALTGR:-0} == 1 ]]; then
    as --32 "$root/tests/altgr_guest.s" -o "$work/altgr.o"
    ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o "$work/altgr.img" "$work/altgr.o"
    truncate -s 1M "$work/altgr.img"
    cp -- "$work/altgr.img" "$work/altgr-original.img"
    python3 -I -B "$root/tests/altgr_smoke.py" "$launcher" "$work"
    cmp "$work/altgr-original.img" "$work/altgr.img"
fi

if [[ ${FISSION_TEST_COMPOSE:-0} == 1 || ${FISSION_TEST_COMPOSE:-0} == stream ]]; then
    as --32 "$root/tests/compose_guest.s" -o "$work/compose.o"
    ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o "$work/compose.img" "$work/compose.o"
    truncate -s 1M "$work/compose.img"
    cp -- "$work/compose.img" "$work/compose-original.img"
    python3 -I -B "$root/tests/compose_smoke.py" "$launcher" "$work"
    cmp "$work/compose-original.img" "$work/compose.img"
fi

if [[ ${FISSION_TEST_POINTER:-0} == 1 || ${FISSION_TEST_LIVE_POINTER:-0} == 1 ||
      ${FISSION_TEST_DRAG:-0} == 1 || ${FISSION_TEST_LIVE_DRAG:-0} == 1 ]]; then
    as --32 "$root/tests/pointer_guest.s" -o "$work/pointer.o"
    ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o "$work/pointer.img" "$work/pointer.o"
    truncate -s 1M "$work/pointer.img"
    cp -- "$work/pointer.img" "$work/pointer-original.img"
fi

if [[ ${FISSION_TEST_POINTER:-0} == 1 ]]; then
    python3 -I -B "$root/tests/pointer_smoke.py" "$launcher" "$work"
    cmp "$work/pointer-original.img" "$work/pointer.img"
fi

if [[ ${FISSION_TEST_LIVE_POINTER:-0} == 1 ]]; then
    python3 -I -B "$root/tests/live_pointer_smoke.py" "$launcher" "$work"
    cmp "$work/pointer-original.img" "$work/pointer.img"
fi

if [[ ${FISSION_TEST_DRAG:-0} == 1 ]]; then
    python3 -I -B "$root/tests/drag_pointer_smoke.py" "$launcher" "$work"
    cmp "$work/pointer-original.img" "$work/pointer.img"
fi

if [[ ${FISSION_TEST_LIVE_DRAG:-0} == 1 ]]; then
    python3 -I -B "$root/tests/live_drag_smoke.py" "$launcher" "$work"
    cmp "$work/pointer-original.img" "$work/pointer.img"
fi

if [[ ${FISSION_TEST_WHEEL:-0} == 1 || ${FISSION_TEST_WHEEL:-0} == buttons ]]; then
    as --32 "$root/tests/wheel_guest.s" -o "$work/wheel.o"
    ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o "$work/wheel.img" "$work/wheel.o"
    truncate -s 1M "$work/wheel.img"
    cp -- "$work/wheel.img" "$work/wheel-original.img"
    python3 -I -B "$root/tests/wheel_smoke.py" "$launcher" "$work"
    cmp "$work/wheel-original.img" "$work/wheel.img"
fi

if [[ ${FISSION_TEST_CATALOGUE:-0} == 1 ]]; then
    command -v zenity >/dev/null || { echo 'Missing zenity' >&2; exit 1; }
    python3 -I -B "$root/tests/catalogue_desk_smoke.py" "$launcher" "$image" "$work"
    if [[ -n ${FISSION_TEST_MODEL:-} ]]; then
        python3 -I -B "$root/tests/catalogue_assistant_smoke.py" "$launcher" "$image" "$work"
    fi
fi

if [[ ${FISSION_TEST_LINUX_CONSOLE:-0} == 1 ]]; then
    python3 -I -B "$root/tests/linux_console_smoke.py" "$launcher" "$image" "$work"
fi

if [[ ${FISSION_TEST_FIRMWARE:-0} == 1 ]]; then
    python3 -I -B "$root/tests/firmware_setup_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_SETUP:-0} == 1 ]]; then
    python3 -I -B "$root/tests/startup_smoke.py" "$launcher" "$image" "$work"
fi

if [[ ${FISSION_TEST_MEDIA:-0} == 1 ]]; then
    command -v zenity >/dev/null || { echo 'Missing zenity' >&2; exit 1; }
    python3 -I -B "$root/tests/media_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_SAVED:-0} == 1 ]]; then
    command -v zenity >/dev/null || { echo 'Missing zenity' >&2; exit 1; }
    python3 -I -B "$root/tests/saved_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_SETTINGS:-0} == 1 ]]; then
    command -v zenity >/dev/null || { echo 'Missing zenity' >&2; exit 1; }
    python3 -I -B "$root/tests/settings_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_SNAPSHOT:-0} == 1 ]]; then
    command -v zenity >/dev/null || { echo 'Missing zenity' >&2; exit 1; }
    python3 -I -B "$root/tests/snapshot_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_ARCHIVE:-0} == 1 ]]; then
    python3 -I -B "$root/tests/archive_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_HUB:-0} == 1 ]]; then
    python3 -I -B "$root/tests/hub_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_LIBRARY:-0} == 1 ]]; then
    python3 -I -B "$root/tests/library_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_LIBRARY_SEARCH:-0} == 1 ]]; then
    python3 -I -B "$root/tests/library_search_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_LIBRARY_ATTACH:-0} == 1 ]]; then
    python3 -I -B "$root/tests/library_attach_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_ISO_LIBRARY:-0} == 1 ]]; then
    python3 -I -B "$root/tests/iso_library_smoke.py" "$launcher" "$work"
fi

if [[ ${FISSION_TEST_STORAGE:-0} == 1 ]]; then
    command -v zenity >/dev/null || { echo 'Missing zenity' >&2; exit 1; }
    python3 -I -B "$root/tests/storage_smoke.py" "$launcher" "$work"
fi

python3 -I -B - "$launcher" "$image" "$root/tests" <<'PY'
import json
import select
import subprocess
import sys
import time

launcher, image, helpers = sys.argv[1:]
sys.path.insert(0, helpers)
from startup_smoke import window as stable_window

desk = subprocess.Popen(
    [launcher, "--json", "desk", image, "--accel", "tcg", "--requests"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
)


def receipt(action, expected, report=False):
    deadline = time.monotonic() + 15
    line = bytearray()
    while b"\n" not in line:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([desk.stdout], [], [], remaining)[0]:
            raise SystemExit(f"No complete response after {action} decision")
        chunk = desk.stdout.read(4096)
        if not chunk or len(line) + len(chunk) > 65536:
            raise SystemExit(f"Missing or oversized reply to {action}")
        line.extend(chunk)
    if json.loads(line) != expected:
        raise SystemExit(f"Expected {expected} for {action}")
    if report:
        print(json.dumps(expected, separators=(",", ":")), flush=True)


def request(window, action, allow, state=None, *, report=True):
    # Send one request and wait for its receipt before sending another.
    desk.stdin.write((action + "\n").encode("ascii"))
    # Allow a full redraw. No completed action may arrive before the click.
    if select.select([desk.stdout], [], [], 1)[0]:
        raise SystemExit(f"Unexpected response before {action} approval")
    geometry = subprocess.check_output(
        ["xdotool", "getwindowgeometry", "--shell", window], text=True, timeout=5,
    )
    fields = dict(line.split("=", 1) for line in geometry.splitlines())
    x = int(fields["WIDTH"]) * (632 if allow else 852) // 1000
    y = int(fields["HEIGHT"]) * 770 // 1000
    subprocess.run(
        ["xdotool", "mousemove", "--window", window, str(x), str(y), "sleep", "0.08",
         "click", "1"], check=True, timeout=5,
    )
    expected = {"event": "completed", "action": action} if allow else {"event": "denied"}
    if state is not None:
        expected["state"] = state
    receipt(action, expected, report)
    time.sleep(0.25)


try:
    stable_window(desk)
    # Only the desk may send approval decisions. The request pipe can't vote.
    desk.stdin.write(b"1 allow\n")
    receipt("forged approval", {"event": "denied"})
    # SDL may replace its initial X window on the first surface update.
    # The receipt arrives only after Fission has confirmed that frame.
    window = stable_window(desk)
    request(window, "pause", True)
    request(window, "status", True, "paused")
    request(window, "resume", False)
    request(window, "status", True, "paused", report=False)
    request(window, "resume", True)
    request(window, "status", True, "running", report=False)
    request(window, "shutdown", True)
    if desk.wait(timeout=10) != 0 or desk.stdout.read():
        raise SystemExit("Unexpected exit or trailing messages after shutdown")
finally:
    desk.stdin.close()
    if desk.poll() is None:
        desk.terminate()
        try:
            desk.wait(timeout=5)
        except subprocess.TimeoutExpired:
            desk.kill()
            desk.wait()
    desk.stdout.close()
PY
if [[ -n ${FISSION_TEST_MODEL:-} ]]; then
    python3 -I -B "$root/tests/assistant_smoke.py" "$launcher" "$image" "$work"
fi
if [[ $# == 0 ]]; then cmp "$work/original.img" "$image"; fi
echo 'Fission desktop approval smoke test passed.'
