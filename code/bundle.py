# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Shared descriptor checks for managed disks, recovery and folder accounting."""

from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat

from media import MAX_DISK_BYTES


_MARKER = "machine.fission"
_SNAPSHOT = "snapshot.fission"
_DISKS = {"raw": "disk.img", "qcow2": "disk.qcow2"}
_DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_CREATE = os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


def _capacity(value):
    if type(value) is not int or not 512 <= value <= MAX_DISK_BYTES or value % 512:
        raise ValueError("Saved disks must use whole sectors and fit within 256 GiB.")


def _variables_size(size):
    # The 4 MiB OVMF pair has a larger code image than variable store.
    if type(size) is not int or not 0 < size < 2 * 1024**2 or size % 4096:
        raise ValueError("Invalid saved UEFI settings length.")


@contextmanager
def _directory(path, *, create=False):
    # Walk from a pinned starting point. Do not follow a symlink even in
    # the parent of a machine.fission selected through a file picker.
    fd = os.open(path.anchor or ".", _DIRECTORY | os.O_PATH)
    try:
        for part in path.parts:
            if part == path.anchor:
                continue
            try:
                child = os.open(part, _DIRECTORY | os.O_PATH, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass  # A competing creator still has to pass the same directory checks.
                child = os.open(part, _DIRECTORY | os.O_PATH, dir_fd=fd)
            os.close(fd)
            fd = child
        readable = os.open(".", _DIRECTORY | os.O_RDONLY, dir_fd=fd)
        try:
            yield readable
        finally:
            os.close(readable)
    finally:
        os.close(fd)


def _private(fd, directory=False):
    info = os.fstat(fd)
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    mode = 0o700 if directory else 0o600
    if not kind or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != mode:
        raise ValueError("Expected an owner-only machine directory and private regular files without hard links.")
    return info


@contextmanager
def _file(directory, name, flags):
    # Reject special files before requesting any access to their contents.
    ref = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
    try:
        _private(ref)
        fd = os.open(f"/proc/self/fd/{ref}", flags | os.O_CLOEXEC)
    finally:
        os.close(ref)
    try:
        yield fd
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Descriptor:
    kind: str
    capacity: int
    digest: str | None = None
    variables_size: int = 0
    variables_digest: str = ""

    def encode(self):
        disk = f"{self.kind} {self.capacity}"
        if self.digest is None:
            return f"fission.machine.v1 {disk}\n".encode("ascii")
        if not self.variables_size:
            return f"fission.snapshot.v1 {disk} {self.digest}\n".encode("ascii")
        return (f"fission.snapshot.v2 {disk} {self.digest} "
                f"{self.variables_size} {self.variables_digest}\n").encode("ascii")


def descriptor(directory, *, snapshot):
    name = _SNAPSHOT if snapshot else _MARKER
    with _file(directory, name, os.O_RDONLY) as marker:
        data = os.pread(marker, 256, 0)
    disk = rb"(raw|qcow2) ([1-9][0-9]{0,11})"
    if snapshot:
        pattern = (rb"fission\.snapshot\.v([12]) " + disk
                   + rb" ([0-9a-f]{64})(?: ([1-9][0-9]{0,6}) ([0-9a-f]{64}))?\n")
    else:
        pattern = rb"fission\.machine\.v(1) " + disk + rb"\n"
    match = re.fullmatch(pattern, data)
    if match is None:
        raise ValueError(f"Unknown or malformed {name} descriptor.")
    kind = match[2].decode("ascii")
    capacity = int(match[3])
    _capacity(capacity)
    if not snapshot:
        return Descriptor(kind, capacity)
    if (match[1] == b"2") != bool(match[5]):
        raise ValueError("The snapshot version disagrees with its UEFI settings.")
    if not match[5]:
        return Descriptor(kind, capacity, match[4].decode("ascii"))
    size = int(match[5])
    _variables_size(size)
    return Descriptor(kind, capacity, match[4].decode("ascii"), size, match[6].decode("ascii"))


def folder_path(parent):
    # Use the pinned parent even for a relative path inside a bundle.
    location = Path(os.readlink(f"/proc/self/fd/{parent}"))
    if any(part.endswith((".fission", ".fission-snapshot")) for part in location.parts):
        raise ValueError("Choose a location outside the machine or snapshot folder.")
    return location


def _publish(parent, staging, name):
    # Plain rename can replace an empty directory created during the copy.
    # Linux RENAME_NOREPLACE makes the final name reservation atomic.
    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, "renameat2"):
        raise OSError("Machine creation requires Linux renameat2.")
    if libc.renameat2(parent, os.fsencode(staging), parent, os.fsencode(name), 1) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), name)
