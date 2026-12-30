# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Build disposable x86-64 UEFI boot media with GNU binutils and Python alone."""

from pathlib import Path
import struct
import subprocess
import tempfile


def _application(bios=False, *, variables=False):
    source = Path(__file__).with_name("uefi_guest.s")
    with tempfile.TemporaryDirectory() as directory:
        obj = Path(directory) / "guest.o"
        binary = Path(directory) / "guest.bin"
        machine = ["--32", "--defsym", "BIOS=1"] if bios else ["--64"]
        if variables:
            machine.extend(["--defsym", "VARIABLES=1"])
        linker = (["-m", "elf_i386", "-Ttext", "0x7c00", "--oformat", "binary"] if bios else
                  ["-m", "i386pep", "--subsystem", "10", "--no-insert-timestamp", "--image-base", "0"])
        subprocess.run(["as", *machine, source, "-o", obj], check=True)
        subprocess.run(["ld", *linker, "-s", "-e", "_start", "-o", binary, obj], check=True)
        return binary.read_bytes()


def _esp(hidden=0, *, variables=False):
    # A 1.44 MiB FAT12 volume with two FATs, 224 root entries and one sector per cluster.
    app = _application(variables=variables)
    image = bytearray(2880 * 512)
    struct.pack_into("<3s8sHBHBHHBHHHII", image, 0, b"\xeb\x3c\x90", b"FISSION ", 512, 1, 1,
                     2, 224, 2880, 0xf0, 9, 18, 2, hidden, 0)
    struct.pack_into("<BBBI11s8s", image, 36, 0, 0, 0x29, 1, b"NO NAME    ", b"FAT12   ")
    image[510:512] = b"\x55\xaa"

    # Clusters 2 and 3 are directories. Cluster 4 begins BOOTX64.EFI.
    last = 3 + (len(app) + 511) // 512
    if last >= 2849:
        raise ValueError("EFI fixture exceeds the FAT volume.")
    fat = bytearray(9 * 512)
    for index, value in enumerate([0xff0, 0xfff, 0xfff, 0xfff, *range(5, last + 1), 0xfff]):
        offset = index * 3 // 2
        word = int.from_bytes(fat[offset:offset + 2], "little") | value << (4 * (index % 2))
        struct.pack_into("<H", fat, offset, word)
    image[512:19 * 512] = fat * 2

    def entry(sector, slot, name, cluster, size=0):
        struct.pack_into("<11sB14xHI", image, sector * 512 + slot * 32, name.ljust(11), 0x20 if size else 0x10,
                         cluster, size)

    entry(19, 0, b"EFI", 2)
    for cluster in (2, 3):
        entry(31 + cluster, 0, b".", cluster)
        entry(31 + cluster, 1, b"..", 0 if cluster == 2 else 2)
    entry(33, 2, b"BOOT", 3)
    entry(34, 2, b"BOOTX64 EFI", 4, len(app))
    image[35 * 512:35 * 512 + len(app)] = app
    return image


def build_disk(path, *, variables=False):
    """Create a raw MBR disk with a removable-media fallback EFI loader."""
    esp = _esp(hidden=2048, variables=variables)
    disk = bytearray(2048 * 512)
    struct.pack_into("<B3sB3sII", disk, 446, 0, b"\xfe\xff\xff", 0xef, b"\xfe\xff\xff", 2048, len(esp) // 512)
    disk[510:512] = b"\x55\xaa"
    with Path(path).open("xb") as stream:
        stream.write(disk)
        stream.write(esp)
    return Path(path)


def build_iso(path, *, dual=False, variables=False):
    """Create an EFI default entry or a BIOS default with a final EFI section."""
    esp = _esp(variables=variables)
    disc = bytearray(24 * 2048)
    for number, kind in ((16, 1), (17, 0), (18, 255)):
        struct.pack_into("<B5sB", disc, number * 2048, kind, b"CD001", 1)

    # Minimal ISO 9660 root directory and both byte orders of the path table.
    pvd = 16 * 2048
    disc[pvd + 8:pvd + 72] = b"FISSION".ljust(32) + b"FISSION_EFI".ljust(32)
    blocks = (len(disc) + len(esp)) // 2048
    for offset, order, lba in ((0, "<", 20), (1, ">", 21)):
        struct.pack_into(order + "I", disc, pvd + 80 + offset * 4, blocks)
        for field, value in ((120, 1), (124, 1), (128, 2048)):
            struct.pack_into(order + "H", disc, pvd + field + offset * 2, value)
        struct.pack_into(order + "I", disc, pvd + 132 + offset * 4, 10)
        struct.pack_into(order + "I", disc, pvd + 140 + offset * 8, lba)
        struct.pack_into(order + "BBIHBB", disc, lba * 2048, 1, 0, 22, 1, 0, 0)
    for at, identifier in ((pvd + 156, 0), (22 * 2048, 0), (22 * 2048 + 34, 1)):
        struct.pack_into("<BBI", disc, at, 34, 0, 22)
        struct.pack_into(">I", disc, at + 6, 22)
        struct.pack_into("<I", disc, at + 10, 2048)
        struct.pack_into(">I", disc, at + 14, 2048)
        struct.pack_into("7sB2x4sBB", disc, at + 18, bytes([126, 1, 1, 0, 0, 0, 0]), 2,
                         b"\x01\0\0\x01", 1, identifier)
    disc[pvd + 881] = 1

    # El Torito addresses are in 2048-byte blocks, load sizes in 512-byte sectors.
    struct.pack_into("<32s32xI", disc, 17 * 2048 + 7, b"EL TORITO SPECIFICATION", 19)
    catalog = 19 * 2048
    struct.pack_into("<BB28xH", disc, catalog, 1, 0 if dual else 0xef, 0xaa55)
    checksum = -sum(struct.unpack_from("<16H", disc, catalog)) & 0xffff
    struct.pack_into("<H", disc, catalog + 28, checksum)
    entry = catalog + 32
    if dual:
        disc[23 * 2048:23 * 2048 + 512] = _application(bios=True)
        struct.pack_into("<B5xHI", disc, entry, 0x88, 1, 23)
        struct.pack_into("<BBH", disc, entry + 32, 0x91, 0xef, 1)
        entry += 64
    struct.pack_into("<B5xHI", disc, entry, 0x88, len(esp) // 512, 24)
    with Path(path).open("xb") as stream:
        stream.write(disc)
        stream.write(esp)
    return Path(path)
