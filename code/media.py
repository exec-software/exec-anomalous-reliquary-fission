# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Descriptor-pinned boot images and private machine disks on Linux."""

import fcntl
import os
from pathlib import Path
import stat
import struct
from contextlib import contextmanager
from dataclasses import dataclass
from io import FileIO
from typing import Iterator


MAX_DISK_BYTES = 32 * 1024**3
QCOW_METADATA_BYTES = 1024**3


@dataclass(frozen=True)
class Media:
    fd: int
    kind: str
    # Source length for read-only inputs, virtual capacity for a saved disk.
    size: int
    persistent: bool = False


class MediaChanged(ValueError):
    """An offline input needs a new selection and review."""


@dataclass(frozen=True, kw_only=True)
class _Selection(Media):
    # The file object belongs to this selection alone. A later open can
    # reuse the same descriptor number for the very same inode.
    owner: FileIO
    original: os.stat_result


def _check_qcow2(header: bytes, size: int, read) -> None:
    # Only self-contained, clean images. Never follow a backing chain or a
    # data-file reference, even when its name looks local.
    if len(header) < 104:
        raise ValueError("truncated qcow2 header")
    version, backing, name_len, bits, capacity, encryption = struct.unpack_from(
        ">IQIIQI", header, 4
    )
    if version not in (2, 3) or not 9 <= bits <= 21 or not capacity:
        raise ValueError("invalid or unsupported qcow2 geometry")
    if backing or name_len:
        raise ValueError("qcow2 backing files are not allowed")
    if encryption or any(header[60:72]):
        raise ValueError("encrypted qcow2 images and internal snapshots are unsupported")
    cluster = 1 << bits
    # Bound the two top-level metadata tables before reporting a usable
    # image. QEMU remains responsible for checking the full allocation map.
    entries, l1, refs, ref_clusters = struct.unpack_from(">IQQI", header, 36)
    if entries * cluster * (cluster // 8) < capacity:
        raise ValueError("qcow2 L1 table cannot address the declared disk size")
    for offset, length in ((l1, entries * 8), (refs, ref_clusters * cluster)):
        if not length or offset < cluster or offset % cluster or offset + length > size:
            raise ValueError("invalid or truncated qcow2 metadata table")
    start = 72
    if version == 3:
        # Includes dirty, corrupt, external data, non-default compression,
        # extended L2 entries and all unknown feature bits.
        if any(header[72:96]):
            raise ValueError("unsupported qcow2 features or unclean image")
        order, start = struct.unpack_from(">II", header, 96)
        if order != 4 or start not in (104, 112) or any(header[104:start]):
            raise ValueError("unsupported qcow2 header extension")
    # The feature name table is descriptive. Reject all other extensions,
    # including references whose corresponding feature flag is absent.
    extensions = read(cluster - start, start)
    offset = 0
    while offset + 8 <= len(extensions):
        tag, length = struct.unpack_from(">II", extensions, offset)
        if tag == 0 and length == 0:
            return
        if tag != 0x6803F857 or length % 48:
            raise ValueError("unsupported qcow2 extension")
        offset += 8 + length
    raise ValueError("truncated qcow2 extension table")


def _check_iso(fd: int, size: int) -> None:
    # The x86 host uses BIOS. Require a bootable x86 default entry rather
    # than accepting an arbitrary data disc or a UEFI-only image.
    record = os.pread(fd, 75, 17 * 2048)
    if not record.startswith(b"\x00CD001\x01EL TORITO SPECIFICATION") or len(record) < 75:
        raise ValueError("ISO has no El Torito boot record")
    catalog = os.pread(fd, 64, int.from_bytes(record[71:75], "little") * 2048)
    if (
        len(catalog) != 64
        or catalog[:2] != b"\x01\x00"
        or catalog[30:33] != b"\x55\xaa\x88"
        or sum(struct.unpack_from("<16H", catalog)) % 65536
    ):
        raise ValueError("ISO has no valid x86 BIOS default boot entry")
    sectors, sector = struct.unpack_from("<HI", catalog, 38)
    if not sector or not sectors or sector * 2048 + sectors * 512 > size:
        raise ValueError("ISO boot image is outside the disc")


def _identify(fd: int, size: int) -> str:
    header = os.pread(fd, 512, 0)
    if header.startswith(b"fission.archive."):
        raise ValueError("Use restore-archive to create a machine before booting this archive.")
    if header.startswith(b"QFI\xfb"):
        _check_qcow2(header, size, lambda length, offset: os.pread(fd, length, offset))
        return "qcow2"
    # A hybrid ISO can also carry a valid hard disk boot signature.
    if os.pread(fd, 7, 16 * 2048) == b"\x01CD001\x01":
        _check_iso(fd, size)
        return "iso"
    if header[510:] == b"\x55\xaa" and size % 512 == 0:
        return "raw"
    raise ValueError("expected a BIOS disk, bootable ISO or standalone qcow2 image")


@contextmanager
def open_media(path: str) -> Iterator[Media]:
    """Pin one regular file until QEMU inherits it through pass_fds."""
    # The graphical picker can show the internal disk beside its marker.
    # Do not mistake it for an ordinary image and skip snapshot verification.
    target = Path(path).absolute()
    if target.suffix.lower() == ".fission-archive":
        raise ValueError("Use restore-archive to create a machine before booting this archive.")
    if target.parent.suffix == ".fission-snapshot" and target.name in ("disk.img", "disk.qcow2"):
        raise ValueError("Select snapshot.fission to verify and restore this disk.")
    # O_PATH allows us to reject devices, FIFOs and symlinks before opening
    # them for I/O. Reopen the pinned inode, never the caller's name.
    ref = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(ref).st_mode):
            raise ValueError("media must be a regular file, not a link or device")
        fd = os.open(f"/proc/self/fd/{ref}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    finally:
        os.close(ref)
    with os.fdopen(fd, "rb", buffering=0) as owner:
        original = os.fstat(fd)
        kind = _identify(fd, original.st_size)
        image = _Selection(fd, kind, original.st_size, owner=owner, original=original)
        _check_version(image)
        yield image


def _check_version(image: _Selection) -> os.stat_result:
    info = os.fstat(image.fd)
    # Renaming or unlinking the pathname changes ctime, but the reviewed
    # inode remains pinned. Never resolve the operator's path again.
    if (not os.path.samestat(info, image.original) or info.st_size != image.size
            or info.st_mtime_ns != image.original.st_mtime_ns):
        raise MediaChanged("The selected image changed. Choose it again to review it.")
    return info


def check_source(image: Media) -> os.stat_result:
    """Require a live read-only selection with the original format and file version."""
    if (not isinstance(image, _Selection) or image.persistent is not False
            or image.owner.closed or image.owner.fileno() != image.fd):
        raise MediaChanged("This image selection expired. Choose the image again.")
    try:
        _check_version(image)
        flags = fcntl.fcntl(image.fd, fcntl.F_GETFL)
        if (flags & os.O_PATH or flags & os.O_ACCMODE != os.O_RDONLY
                or _identify(image.fd, image.size) != image.kind):
            raise ValueError("Unexpected image mode or format.")
        return _check_version(image)
    except (OSError, ValueError) as exc:
        # Once rejected, even restoring the previous bytes cannot authorize
        # another attempt on the same selection.
        image.owner.close()
        raise MediaChanged("The selected image changed or became unreadable. Choose it again.") from exc


def validate_disk(fd: int, kind: str, capacity: int) -> None:
    """Recheck saved geometry on open and again at the end of setup."""
    validate_layout(kind, capacity, os.fstat(fd).st_size, lambda length, offset: os.pread(fd, length, offset))


def validate_layout(kind: str, capacity: int, size: int, read) -> None:
    """Validate disk geometry using at most the first qcow2 cluster (2 MiB)."""
    if (kind not in ("raw", "qcow2") or type(capacity) is not int
            or not 512 <= capacity <= MAX_DISK_BYTES or capacity % 512):
        raise ValueError("invalid saved disk capacity or format")
    if kind == "raw":
        # A blank installer target need not have a boot signature yet.
        if size != capacity:
            raise ValueError("The raw disk size differs from its saved capacity.")
    else:
        header = read(512, 0)
        if (header[:4] != b"QFI\xfb" or size > capacity + QCOW_METADATA_BYTES
                or int.from_bytes(header[24:32], "big") != capacity):
            raise ValueError("The qcow2 disk does not match its saved geometry.")
        _check_qcow2(header, size, read)


def _check_drive(media: Media) -> os.stat_result:
    # QEMU reopens the inode via /proc. Check the original access mode before
    # building a writable drive, even when the caller owns the source image.
    if type(media.persistent) is not bool:
        raise ValueError("invalid disk mode")
    if not media.persistent:
        return check_source(media)
    flags = fcntl.fcntl(media.fd, fcntl.F_GETFL)
    info = os.fstat(media.fd)
    if not stat.S_ISREG(info.st_mode) or flags & os.O_PATH or flags & os.O_ACCMODE != os.O_RDWR:
        raise ValueError("drive descriptor does not match the requested disk mode")
    # A change during review must not turn this into a shared or
    # unlinked disk whose writes would disappear after the last close.
    if info.st_nlink != 1 or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("saved disk is no longer a private, singly linked file")
    validate_disk(media.fd, media.kind, media.size)
    return info


def qemu_args(
    media: Media,
    profile: str,
    memory: int,
    cpus: int,
    accel: str,
    window: bool,
    cdrom: Media | None = None,
) -> list[str]:
    """Build a fixed x86-64 device layout. The caller supplies QMP and serial channels."""
    expected = {"anomalous": "raw", "lambda": "qcow2", "iso": "iso"}
    if profile not in expected or media.kind != expected[profile]:
        raise ValueError("boot profile does not match the image format")
    if type(memory) is not int or not 64 <= memory <= 4096:
        raise ValueError("memory must be 64 to 4096 MiB")
    if type(cpus) is not int or not 1 <= cpus <= 4:
        raise ValueError("CPU count must be 1 to 4")
    if accel not in ("tcg", "kvm") or type(window) is not bool:
        raise ValueError("invalid accelerator or display selection")

    disk = _check_drive(media)
    if cdrom is not None:
        if not media.persistent or media.kind != "raw" or cdrom.kind != "iso" or cdrom.persistent:
            raise ValueError("installation requires a saved raw disk and a read-only BIOS ISO")
        disc = check_source(cdrom)
        if os.path.samestat(disk, disc):
            raise ValueError("invalid or changed installation disc")

    titles = {"anomalous": "Anomalous disk", "lambda": "Lambda disk", "iso": "Boot CD"}
    display = "gtk,gl=off"
    if media.persistent:
        # Closing the console must not bypass the operator's power review.
        display += ",window-close=off"
    args = [
        "-name", "Fission - " + titles[profile],
        "-no-user-config", "-nodefaults", "-no-reboot", "-nic", "none", "-monitor", "none",
        "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
        "-machine", "pc,vmport=off" if profile == "lambda" else "q35",
        "-accel", accel, "-cpu", "host" if accel == "kvm" else "max",
        "-m", str(memory), "-smp", str(cpus),
        "-display", display if window else "none",
    ]
    # The original pathname never reaches QEMU's comma-separated argument
    # parser. Only the separate, writable machine disk bypasses snapshots.
    drive = f"file=/proc/self/fd/{media.fd}"
    writes = ",cache=writethrough" if media.persistent else ",snapshot=on"
    if profile == "lambda":
        args += [
            "-device", "virtio-rng-pci",
            "-device", "virtio-vga,edid=off,xres=1280,yres=800",
            "-global", "isa-fdc.fdtypeA=none",
            "-drive", drive + ",format=qcow2,if=virtio" + writes,
        ]
    else:
        args += ["-vga", "std"]
        if profile == "iso":
            args += ["-drive", drive + ",format=raw,media=cdrom,readonly=on", "-boot", "order=d"]
        else:
            args += ["-drive", drive + ",format=raw" + writes]
            if cdrom is not None:
                args += ["-drive", f"file=/proc/self/fd/{cdrom.fd},format=raw,media=cdrom,readonly=on",
                         "-boot", "order=c,once=d"]
    return args
