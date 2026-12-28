# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Shared descriptor checks for managed disks, recovery and folder accounting."""

from contextlib import contextmanager
import ctypes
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
        raise ValueError("Saved disks must use whole sectors and fit within 32 GiB.")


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


def descriptor(directory, *, snapshot):
    name = _SNAPSHOT if snapshot else _MARKER
    with _file(directory, name, os.O_RDONLY) as marker:
        pattern = (rb"fission\.snapshot\.v1 (raw|qcow2) ([1-9][0-9]{0,10}) ([0-9a-f]{64})\n" if snapshot
                   else rb"fission\.machine\.v1 (raw|qcow2) ([1-9][0-9]{0,10})\n")
        match = re.fullmatch(pattern, os.pread(marker, 128, 0))
    if match is None:
        raise ValueError(f"Unknown or malformed {name} descriptor.")
    kind = match[1].decode("ascii")
    capacity = int(match[2])
    _capacity(capacity)
    return kind, capacity, match[3].decode("ascii") if snapshot else None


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
