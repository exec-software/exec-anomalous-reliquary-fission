# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Filter a private development hub on Xvfb and cancel real setup windows."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from history_smoke import graphical
from snapshot_smoke import setup
from startup_smoke import before_boot, click, window, xdo
from test_media import bios_disk, hybrid_disc


def exercise(launcher, base):
    command = [launcher, "hub", "--store", base / "private hub"]
    sdk = base / "empty SDK"
    sdk.mkdir(mode=0o700)
    os.environ["ANDROID_HOME"] = str(sdk)
    linux = base / "Linux.raw"
    anomalous = base / "Images" / "Anomalous.img"
    windows = base / "Windows.iso"
    anomalous.parent.mkdir()
    originals = {linux: bios_disk(), anomalous: bios_disk() + bytes(512), windows: hybrid_disc(efi=True)}
    for path, data in originals.items():
        path.write_bytes(data)
        path.chmod(0o400)
        subprocess.run([*command, "add", path.stem.lower(), path, "--name", path.name],
                       check=True, stdout=subprocess.DEVNULL, timeout=30)

    # Catch even a short-lived launch between two checks of the desk process.
    probe = base / "qemu-system-x86_64"
    probe.write_text('#!/bin/sh\ntouch "${0%/*}/unexpected-launch"\nexit 1\n')
    probe.chmod(0o700)
    os.environ["PATH"] = str(base) + os.pathsep + os.environ["PATH"]

    def wait_for(view):
        deadline = time.monotonic() + 30
        while desk.poll() is None and time.monotonic() < deadline:
            for path in base.glob("fission-ny-*/" + view):
                if path.is_file():
                    return path
            time.sleep(0.05)
        raise RuntimeError(f"Missing {view} view in the development hub.")

    def verify_hub(record, category):
        before_boot(desk, base)
        header, *lines = record.read_text(encoding="ascii").splitlines()
        rows = [line.split("|") for line in lines]
        labels = [(path.stem.lower(), path.name) for path in originals]
        if header != f"{category}|1|0" or [(row[0], row[1]) for row in rows] != labels:
            raise RuntimeError(f"Unexpected hub filter or inventory: {header}, {rows}")

    with graphical([*command, "--window"], base) as (desk, screen):
        verify_hub(wait_for("hub"), "all")
        # Slot one means a different image under each filter. All restores
        # the cross-platform order, with Windows back in slot three.
        for key, slot, expected in (("w", "1", windows), ("a", "1", anomalous),
                                    ("l", "1", linux), ("0", "3", windows)):
            xdo("windowfocus", "--sync", screen, "key", "--delay", "100", key, slot)
            wait_for("setup")
            review = setup(desk, base, expected, "temporary")
            xdo("windowfocus", "--sync", review, "key", "Escape")
            record = wait_for("hub")
            screen = window(desk)
            verify_hub(record, "all" if key == "0" else expected.stem.lower())
        xdo("key", "Escape")

    if (base / "unexpected-launch").exists() or any(path.read_bytes() != data for path, data in originals.items()):
        raise RuntimeError("Hub browsing launched QEMU or changed source media.")
    print("Verified hub filters, setup selection and return after cancellation without launching QEMU.")

    # Publish only discovery metadata. No emulator or SDK executables can
    # run. Cancel a synthetic picker, then cancel the second review.
    device = "android-36/default/x86_64"
    image = sdk / "system-images" / device
    image.mkdir(parents=True)
    for name in ("system.img", "vendor.img", "ramdisk.img", "kernel-ranchu"):
        (image / name).write_bytes(b"fixture")
    (image / "source.properties").write_text(
        "AndroidVersion.ApiLevel=36\nSystemImage.TagId=default\nSystemImage.Abi=x86_64\n")
    sample = base / "test.apk"
    sample.write_bytes(b"PK\x03\x04test")
    digest = hashlib.sha256(sample.read_bytes()).hexdigest()
    dialog = base / "zenity"
    dialog.write_text("""#!/bin/sh
case "$1" in
    --file-selection)
        if [ ! -e "$TMPDIR/picked" ]; then touch "$TMPDIR/picked"; exit 1; fi
        echo "$TMPDIR/test.apk" ;;
    --question) printf '%s\\n' "$@" > "$TMPDIR/review"; exit 1 ;;
    *) touch "$TMPDIR/unexpected-launch"; exit 1 ;;
esac
""")
    dialog.chmod(0o700)
    with graphical([*command, "--window"], base) as (desk, screen):
        for step in ("picked", "review"):
            if step == "picked":
                xdo("key", "--delay", "120", "d", "shift+1")
            else:
                click(screen, 1172, 295)
            deadline = time.monotonic() + 15
            while not (base / step).is_file() and time.monotonic() < deadline:
                time.sleep(.05)
            if not (base / step).is_file():
                raise RuntimeError("The SDK action did not reach its expected dialog.")
            screen = window(desk)
            before_boot(desk, base)
            if not wait_for("hub").read_text().startswith("android|1|0\n"):
                raise RuntimeError("Lost the Android filter after cancelling deployment.")
        xdo("key", "Escape")
    text = (base / "review").read_text()
    if ((base / "unexpected-launch").exists() or str(base) in text
            or any(value not in text for value in ("--default-cancel", "test.apk", device, digest))):
        raise RuntimeError("Incorrect APK confirmation or dispatch after cancellation.")
    print("Verified Android deployment by shortcut and pointer, digest review and cancellation.")


if __name__ == "__main__":
    launcher, work = sys.argv[1:]
    root = Path(work)
    display = ":" + (root / "display").read_text().strip()
    if os.environ.get("DISPLAY") != display or os.environ.get("XAUTHORITY") != str(root / "authority"):
        raise RuntimeError("Run only on the private X server created by desk-smoke.sh.")
    with tempfile.TemporaryDirectory(dir=root) as directory:
        exercise(Path(launcher).resolve(), Path(directory))
