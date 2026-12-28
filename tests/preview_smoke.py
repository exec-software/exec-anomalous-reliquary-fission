# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Compare Fission's actual Xvfb pixels with a private, ticking VGA guest."""

import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from startup_smoke import click, wait_panel, window, xdo


RGB = ((255, 0, 0), (0, 255, 0), (0, 0, 255))


def bands(image):
    # Check solid 9 x 9 patches at the centers of all four bands.
    x = image.width // 2
    result = []
    for index in (1, 3, 5, 7):
        y = image.height * index // 8
        colors = image.crop((x - 4, y - 4, x + 5, y + 5)).getcolors(1)
        result.append(colors[0][1] if colors else None)
    return tuple(result)


def key_marker(image):
    # Recover the six-bit VGA DAC values from the patch at (160, 12).
    rgb = image.getpixel((image.width // 2, image.height // 16))
    low, high, count = (channel >> 2 for channel in rgb)
    return low | (high << 6), count


def check_redraw(launcher, base, sample):
    # Keep the panel fixed while the slot disappears. A running QEMU
    # session could publish another frame before the theme key arrives.
    lib = Path(launcher).resolve().parent
    binary = lib / "runtime/desk.native"
    if not binary.is_file():
        print("Standalone redraw check requires the packaged controller.")
        return
    with tempfile.TemporaryDirectory(dir=base) as directory:
        root = Path(directory)
        slot = root / "screen"
        slot.mkdir(mode=0o700)
        image = slot / "preview.png"
        image.write_bytes(sample)
        image.chmod(0o600)
        panel = root / "panel"
        guest = "anomalous|256|1|tcg|running|none|0|-|off|0123456789|1|temporary"
        panel.write_text(f"1|{guest}|preview|10:00:00|1")
        fd = os.open(slot, os.O_DIRECTORY | os.O_RDONLY)
        try:
            command = [binary, lib / "runtime/linux-nested.so", lib / "code/fission.nildata", panel]
            desk = subprocess.Popen(command, env=dict(os.environ, ND_PREVIEW_DIR_FD=str(fd)),
                                    pass_fds=(fd,), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0)
        finally:
            os.close(fd)

        def reply(expected):
            if not select.select([desk.stdout], [], [], 5)[0] or desk.stdout.readline() != expected:
                raise RuntimeError(f"Expected display reply {expected!r}.")

        def repaint():
            xdo("key", "t")
            if select.select([desk.stdout], [], [], 0.25)[0]:
                raise RuntimeError("Redrawing the same image repeated a display reply.")

        try:
            reply(b"ready\n")
            window(desk)
            update = root / "new"
            update.write_text(f"2|{guest}|watch|10:00:00|1")
            update.replace(panel)
            reply(b"2 shown 1\n")
            repaint()
            image.unlink()
            xdo("key", "t")
            reply(b"2 missing 1\n")
            repaint()
        finally:
            # This isolated renderer has no host to handle a close request.
            desk.kill()
            desk.wait(timeout=5)
            desk.stdout.close()
    print("A redraw reported withdrawal once without repeating a frame acknowledgement.")


def exercise(launcher, base):
    display = ":" + (base / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(base / "authority"):
        raise RuntimeError("Run this test only through desk-smoke.sh on its private X server.")
    command = [launcher, "--json", "desk", base / "preview.img", "--accel", "tcg", "--requests"]
    with graphical(command, base) as (desk, screen):
        wait_panel(desk, base, "running")
        panel, = base.glob("fission-ny-*/panel")
        frame = panel.parent / "screen" / "preview.png"
        geometry = dict(line.split("=") for line in xdo("getwindowgeometry", "--shell", screen).splitlines())
        left, top, width, height = (int(geometry[key]) for key in ("X", "Y", "WIDTH", "HEIGHT"))
        # The aspect-fit guest is centered in the middle 64.4% of the desk.
        box = (left, top + height * 128 // 1000, left + width, top + height * 772 // 1000)

        def displayed():
            return ImageGrab.grab(bbox=box, xdisplay=display).convert("RGB")

        def pixels():
            return bands(displayed())

        def caption():
            # A paused guest has identical pixels before and after refresh.
            # Wait for the new still number on the actual window as well.
            area = (left + width * 40 // 1000, top + height * 820 // 1000,
                    left + width * 320 // 1000, top + height * 880 // 1000)
            return ImageGrab.grab(bbox=area, xdisplay=display).tobytes()

        def fields():
            return panel.read_text(encoding="ascii").split("|")

        def published_pixels():
            with Image.open(frame) as image:
                expected = bands(image.convert("RGB"))
            if expected[:3] != RGB or expected[3] is None or expected[3][1] != 255:
                raise RuntimeError(f"Unexpected BIOS pattern: {expected}")
            return expected

        def wait_ticks(start, count, marker=None):
            # Each new clock color must reach the real window. A changing
            # host counter or an updated PNG alone is not sufficient.
            seen = {pixels()}
            number = int(start[15])
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and desk.poll() is None:
                current = fields()
                if (current[0] != start[0] or current[5:7] != ["running", "none"]
                        or current[10:12] != start[10:12] or current[13] != start[13]):
                    raise RuntimeError(f"Controls or guest changed during automatic refresh: {current}")
                if int(current[15]) > number:
                    expected = published_pixels()
                    visible = displayed()
                    if expected not in seen and bands(visible) == expected and fields() == current:
                        if marker is not None:
                            observed = key_marker(visible)
                            # A fresh frame can precede BIOS consumption.
                            # Wait for the guest without resending the key.
                            if observed[1] < marker[1]:
                                time.sleep(0.04)
                                continue
                            if observed != marker:
                                raise RuntimeError(f"Expected BIOS scan and count {marker}, saw {observed}.")
                        seen.add(expected)
                        number = int(current[15])
                        if len(seen) == count + 1:
                            return
                time.sleep(0.04)
            raise RuntimeError(f"Expected {count} changing VGA frames, saw {len(seen) - 1}.")

        def receipt(action, allow=False, state=None):
            desk.stdin.write((action + "\n").encode("ascii"))
            expected = {"event": "denied"}
            if allow:
                wait_panel(desk, base, state, action)
                if select.select([desk.stdout], [], [], 0)[0]:
                    raise RuntimeError(f"Unexpected reply before approving {action}.")
                click(screen, width * 632 // 1000, height * 770 // 1000)
                expected = {"event": "completed", "action": action}
            if not select.select([desk.stdout], [], [], 10)[0] or json.loads(desk.stdout.read(4096)) != expected:
                raise RuntimeError(f"Expected {expected} for {action}.")

        def change_view(state, key):
            before = fields()
            previous = caption()
            view = "desk" if key == "Escape" else "preview"
            if key == "click":
                click(screen, width * 340 // 1000, height * 480 // 1000)
            elif key == "freeze":
                # A frame published between press and release must not
                # clear the pressed control or invalidate its revision.
                xdo("mousemove", "--window", screen, str(width * 480 // 1000),
                    str(height * 846 // 1000), "mousedown", "1")
                try:
                    wait_ticks(fields(), 1)
                finally:
                    xdo("mouseup", "1")
            else:
                if key == "a":
                    view = "watch"
                xdo("key", key)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and desk.poll() is None:
                current = fields()
                if int(current[0]) > int(before[0]):
                    if current[5:7] != [state, "none"] or current[13] != view:
                        raise RuntimeError(f"Unexpected panel after {key}: {current}")
                    if view == "watch":
                        return current
                    if view == "desk":
                        if frame.exists():
                            raise RuntimeError("Escape left a private screen on disk.")
                        if pixels()[:3] != RGB:
                            return
                    else:
                        expected = published_pixels()
                        if pixels() == expected and caption() != previous:
                            return expected
                time.sleep(0.05)
            raise RuntimeError(f"Missing {state} {view} or stale display after {key}.")

        def key_control(x, view, marker):
            before = fields()
            if x is None:
                xdo("key", "k")
            else:
                click(screen, width * x // 1000, height * 846 // 1000)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and desk.poll() is None:
                current = fields()
                if current[0] != before[0]:
                    if (current[13] != view or current[5:7] != ["running", "none"]
                            or current[10:12] != before[10:12]):
                        raise RuntimeError(f"Unexpected guest key panel: {current}")
                    wait_ticks(current, 1, marker)
                    return
                time.sleep(0.04)
            raise RuntimeError(f"Guest key control {x} did not update the desk.")

        for action in ("screen", "preview", "refresh", "watch", "shown", "freeze", "keys", "tap up 1"):
            receipt(action)
        if frame.exists():
            raise RuntimeError("A pipe request captured the guest.")
        original = change_view("running", "v")
        sample = frame.read_bytes()
        before = fields()
        xdo("key", "p", "q")
        for action in ("status", "pause", "resume", "shutdown", "screen", "preview", "refresh", "watch"):
            receipt(action)
        time.sleep(0.4)
        if fields() != before or pixels() != original:
            raise RuntimeError("Preview changed without a local refresh.")
        if change_view("running", "r") == original:
            raise RuntimeError("Refresh did not show a new BIOS tick.")
        watching = change_view("running", "a")
        for action in ("status", "pause", "resume", "shutdown", "watch", "shown " + watching[15], "freeze"):
            receipt(action)
        wait_ticks(watching, 3)
        frozen = change_view("running", "freeze")
        before = fields()
        time.sleep(1.0)
        if fields() != before or pixels() != frozen or published_pixels() != frozen:
            raise RuntimeError("Freeze left automatic refresh active.")
        wait_ticks(change_view("running", "a"), 1, (0, 0))
        key_control(639, "keys", (0, 0))
        before = fields()
        for action in ("tap up " + before[15], before[0] + " tap enter " + before[15], "done", "pause"):
            receipt(action)
        # Physical keys stay local. A press on Up released over Down
        # must send neither key, even if a new frame arrived in between.
        xdo("key", "Up", "Down", "Left", "Right", "Return", "space")
        y = str(height * 846 // 1000)
        xdo("mousemove", "--window", screen, str(width * 80 // 1000), y, "mousedown", "1")
        try:
            wait_ticks(before, 1, (0, 0))
            xdo("mousemove", "--window", screen, str(width * 160 // 1000), y)
        finally:
            xdo("mouseup", "1")
        wait_ticks(before, 2, (0, 0))
        # Up, Down, Left, Right, Esc and Enter must each reach the BIOS
        # exactly once. Never retry a click if its effect is missing.
        for count, scan in enumerate((0x48, 0x50, 0x4B, 0x4D, 0x01, 0x1C), 1):
            key_control(count * 80, "keys", (scan, count))
        key_control(639, "watch", (0x1C, 6))
        before = fields()
        # The margin beside the controls remains read-only on older rows too.
        click(screen, width * 25 // 1000, height * 846 // 1000)
        xdo("key", "Up", "Return")
        wait_ticks(before, 2, (0x1C, 6))
        key_control(None, "keys", (0x1C, 6))
        change_view("running", "Escape")
        before = fields()
        time.sleep(0.8)
        if fields() != before or frame.exists() or pixels()[:3] == RGB:
            raise RuntimeError("Automatic refresh survived leaving the preview.")
        xdo("key", "p")
        wait_panel(desk, base, "paused")
        paused = change_view("paused", "click")
        before = fields()
        xdo("key", "a", "k")
        click(screen, width * 417 // 1000, height * 846 // 1000)
        receipt("resume")
        time.sleep(0.6)
        if fields() != before or pixels() != paused or key_marker(displayed()) != (0x1C, 6):
            raise RuntimeError("A paused guest changed view or received unexpected input.")
        if change_view("paused", "r") != paused:
            raise RuntimeError("The BIOS clock advanced while paused.")
        change_view("paused", "Escape")
        receipt("resume", True, "paused")
        wait_panel(desk, base, "running")
        receipt("shutdown", True, "running")
    check_redraw(launcher, base, sample)


if __name__ == "__main__":
    exercise(sys.argv[1], Path(sys.argv[2]))
    print("Verified VGA refresh, freeze, six BIOS key presses, pause and request isolation.")
