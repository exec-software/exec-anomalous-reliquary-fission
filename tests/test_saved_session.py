# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check bytes written and read by separate, disposable QEMU processes."""

import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = Path(os.environ.get("FISSION_LAUNCHER", ROOT / "fission")).resolve()


def boot_sector(base, *, acpi=False, review=False):
    obj = base / "saved_guest.o"
    binary = base / "sector.bin"
    options = ["--defsym", "WAIT_POWER=1"] if acpi else []
    if review:
        options += ["--defsym", "REVIEW_DISK=1"]
    subprocess.run(["as", "--32", *options, ROOT / "tests/saved_guest.s", "-o", obj], check=True)
    subprocess.run(["ld", "-m", "elf_i386", "-Ttext", "0x7c00", "--oformat", "binary",
                    "-o", binary, obj], check=True)
    return binary.read_bytes()


def installer(sector):
    """Minimal El Torito disc with a no-emulation boot image and no files."""
    block = 2048
    disc = bytearray(24 * block)
    for index, kind in ((16, 1), (17, 0), (18, 255)):
        struct.pack_into("B5sB", disc, index * block, kind, b"CD001", 1)
    struct.pack_into("32s32s", disc, 16 * block + 8, b"FISSION", b"SAVED GUEST")
    struct.pack_into("<I", disc, 16 * block + 80, 24)
    struct.pack_into(">I", disc, 16 * block + 84, 24)
    struct.pack_into("<H", disc, 16 * block + 128, block)
    struct.pack_into(">H", disc, 16 * block + 130, block)
    struct.pack_into("<32s32xI", disc, 17 * block + 7, b"EL TORITO SPECIFICATION", 19)
    catalog = 19 * block
    struct.pack_into("<B29xBB", disc, catalog, 1, 0x55, 0xaa)
    checksum = -sum(struct.unpack_from("<16H", disc, catalog)) & 0xffff
    struct.pack_into("<H", disc, catalog + 28, checksum)
    struct.pack_into("<B5xHI", disc, catalog + 32, 0x88, 4, 20)
    disc[20 * block:20 * block + len(sector)] = sector
    return bytes(disc)


def qcow_sectors(disk, base, *, count=2):
    """Inspect guest-visible sectors after QEMU releases the disk."""
    target = base / "sectors.raw"
    subprocess.run(["qemu-img", "dd", "-f", "qcow2", "-O", "raw", f"if={disk}", f"of={target}",
                    "bs=512", f"count={count}"], check=True, timeout=15)
    return target.read_bytes()


class SavedSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for tool in ("as", "ld", "qemu-system-x86_64"):
            if not shutil.which(tool):
                raise unittest.SkipTest(f"Missing {tool}")
        status = subprocess.run([LAUNCHER, "--json", "status"], capture_output=True, timeout=15)
        fields = json.loads(status.stdout)
        if not (fields["nil_sdk"] or fields.get("native_planner")):
            raise unittest.SkipTest("Set NIL_SDK or FISSION_LAUNCHER for live guest tests")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        self.machine = self.base / "saved guest,one.fission"
        self.entry = self.machine / "machine.fission"
        self.sector = boot_sector(self.base)
        self.assertEqual(len(self.sector), 512)
        self.raw = self.base / "fixture.img"
        self.raw.write_bytes(self.sector + bytes(1024 * 1024 - 512))

    def invoke(self, *args, stdin=subprocess.DEVNULL):
        reply = subprocess.run(
            [LAUNCHER, "--json", *args], cwd=self.base, stdin=stdin,
            env=dict(os.environ, TMPDIR=str(self.scratch)), capture_output=True, timeout=60,
            text=True,
        )
        self.assertEqual(reply.returncode, 0, (reply.stdout, reply.stderr))
        self.assertEqual(list(self.scratch.iterdir()), [])
        return [json.loads(row) for row in reply.stdout.splitlines()]

    def boot(self, machine, event, *extra, accel="tcg"):
        rows = self.invoke("verify", machine, "--accel", accel, "--settle", "0",
                           "--expect-event", event, *extra)
        self.assertTrue(rows[0]["persistent"])
        self.assertEqual(rows[0]["cdrom"], "--cdrom" in extra)
        self.assertEqual([row["observed"] for row in rows if row["event"] == "serial"], [event])
        self.assertEqual(rows[-1]["state"], "stopped")

    def test_cloned_disk_writes_survive_the_first_guest(self):
        before = self.raw.read_bytes()
        self.invoke("create", self.raw, self.machine)
        self.boot(self.machine, "fixture.saved")
        with (self.machine / "disk.img").open("rb") as stream:
            self.assertEqual(stream.read(1024), self.sector * 2)
        self.assertEqual(self.raw.read_bytes(), before)
        self.raw.unlink()
        self.boot(self.entry, "fixture.restored")

    def test_acpi_button_is_acknowledged_by_the_guest_before_exit(self):
        sector = boot_sector(self.base, acpi=True)
        before = sector + bytes(1024 * 1024 - 512)
        self.raw.write_bytes(before)
        self.invoke("create", self.raw, self.machine)
        # The command is read only after the guest has enabled its button
        # handler. Keep the pipe open through exit so EOF cannot cut power.
        read, write = os.pipe()
        with os.fdopen(read, "rb") as reader, os.fdopen(write, "wb") as writer:
            writer.write(b"powerdown\n")
            writer.flush()
            rows = self.invoke("run", self.entry, "--accel", "tcg",
                               "--expect-event", "fixture.saved", stdin=reader)
        self.assertEqual(rows[-3:], [
            {"event": "serial", "observed": "fixture.saved"},
            {"event": "powerdown", "requested": True},
            {"event": "exit", "state": "stopped"},
        ])
        # Only the ACPI handler can write the third copy of this sector.
        with (self.machine / "disk.img").open("rb") as stream:
            self.assertEqual(stream.read(1536), sector * 3)
        self.assertEqual(self.raw.read_bytes(), before)

    @unittest.skipUnless(shutil.which("qemu-img"), "Missing qemu-img")
    def test_qcow2_clone_reopens_after_guest_writes(self):
        source = self.base / "fixture.qcow2"
        subprocess.run(["qemu-img", "convert", "-f", "raw", "-O", "qcow2", self.raw, source],
                       check=True, timeout=15)
        before = source.read_bytes()
        self.invoke("create", source, self.machine)
        self.boot(self.entry, "fixture.saved")
        self.assertEqual(source.read_bytes(), before)
        source.unlink()
        self.boot(self.machine, "fixture.restored")

    def test_install_from_read_only_cd_then_boot_without_it(self):
        source = self.base / "installer.iso"
        before = installer(self.sector)
        source.write_bytes(before)
        source.chmod(0o400)
        self.invoke("create", source, self.machine, "--capacity", "1")
        disk = self.machine / "disk.img"
        self.assertEqual(disk.stat().st_size, 1024 ** 3)
        with disk.open("rb") as stream:
            self.assertEqual(stream.read(1024), bytes(1024))
        self.boot(self.machine, "fixture.installed", "--cdrom", source)
        self.assertEqual(source.read_bytes(), before)
        source.unlink()
        with disk.open("rb") as stream:
            self.assertEqual(stream.read(1024), self.sector * 2)
        self.boot(self.entry, "fixture.restored")

    @unittest.skipUnless(shutil.which("qemu-img"), "Missing qemu-img")
    def test_install_from_read_only_cd_to_blank_qcow2_then_boot_without_it(self):
        engines = ("tcg", "kvm") if os.environ.get("FISSION_TEST_KVM") == "1" else ("tcg",)
        before = installer(self.sector)
        for accel in engines:
            with self.subTest(accel=accel):
                source = self.base / f"setup-{accel},one.iso"
                source.write_bytes(before)
                source.chmod(0o400)
                target = self.base / f"QCOW2 guest,{accel}.fission"
                created = self.invoke("create", source, target, "--disk-format", "qcow2", "--capacity", "1")
                self.assertEqual(created, [dict(event="created", media="qcow2", capacity=1024**3, installer=True)])
                disk = target / "disk.qcow2"
                info = json.loads(subprocess.check_output(
                    ["qemu-img", "info", "-f", "qcow2", "--output=json", disk], timeout=15))
                self.assertEqual(info["virtual-size"], 1024**3)
                self.assertNotIn("backing-filename", info)
                self.assertLess(disk.stat().st_size, info["virtual-size"])
                self.assertEqual(qcow_sectors(disk, self.base), bytes(1024))
                self.boot(target, "fixture.installed", "--cdrom", source, accel=accel)
                self.assertEqual(source.read_bytes(), before)
                source.unlink()
                self.assertEqual(qcow_sectors(disk, self.base), self.sector * 2)
                self.boot(target / "machine.fission", "fixture.restored", accel=accel)
                subprocess.run(["qemu-img", "check", "-q", "-f", "qcow2", disk], check=True, timeout=15)
