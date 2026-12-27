# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private Linux machine directories. Only the managed disk is writable by QEMU."""

from contextlib import contextmanager, ExitStack
import ctypes
import errno
import fcntl
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Iterator

from media import MAX_DISK_BYTES, QCOW_METADATA_BYTES, Media, _identify, validate_disk


_MARKER = "machine.fission"
_DISKS = {"raw": "disk.img", "qcow2": "disk.qcow2"}
_DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_CREATE = os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


def capacity_bytes(source: Media) -> int:
    """Return virtual disk capacity. An optical source has no writable disk."""
    if source.kind == "iso":
        return 0
    if source.kind == "raw":
        return source.size
    if source.kind == "qcow2":
        value = os.pread(source.fd, 8, 24)
        if len(value) == 8:
            return int.from_bytes(value, "big")
    raise ValueError("Invalid source disk geometry.")


def _capacity(value):
    if type(value) is not int or not 512 <= value <= MAX_DISK_BYTES or value % 512:
        raise ValueError("Saved disks must use whole sectors and fit within 32 GiB.")


@contextmanager
def _directory(path):
    # Walk from a pinned starting point. Do not follow a symlink even in
    # the parent of a machine.fission selected through a file picker.
    fd = os.open(path.anchor or ".", _DIRECTORY | os.O_PATH)
    try:
        for part in path.parts:
            if part == path.anchor:
                continue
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


def _lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("This saved machine is already in use.") from None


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


@contextmanager
def open_machine(path) -> Iterator[Media]:
    """Keep the directory and disk locked through the entire review and run."""
    path = Path(path)
    if path.name == _MARKER and not stat.S_ISDIR(path.lstat().st_mode):
        path = path.parent
    if path.suffix != ".fission":
        raise ValueError("Select a .fission directory or its machine.fission file.")
    with _directory(path) as directory:
        _private(directory, directory=True)
        _lock(directory)
        with _file(directory, _MARKER, os.O_RDONLY) as marker:
            match = re.fullmatch(rb"fission\.machine\.v1 (raw|qcow2) ([1-9][0-9]{0,10})\n",
                                 os.pread(marker, 64, 0))
        if match is None:
            raise ValueError("Unknown or malformed Fission machine descriptor.")
        kind = match[1].decode("ascii")
        capacity = int(match[2])
        _capacity(capacity)
        with _file(directory, _DISKS[kind], os.O_RDWR) as fd:
            _lock(fd)
            _private(fd)
            validate_disk(fd, kind, capacity)
            try:
                yield Media(fd, kind, capacity, persistent=True)
            finally:
                os.fsync(fd)


def _copy_disk(source, target):
    before = os.fstat(source.fd)
    if before.st_size != source.size:
        raise ValueError("The source disk changed before copying.")
    # Skip holes. Filesystems without extent lookups can still produce a
    # sparse destination by skipping chunks that contain only zeroes.
    os.ftruncate(target, source.size)
    offset = 0
    while offset < source.size:
        try:
            offset = os.lseek(source.fd, offset, os.SEEK_DATA)
            end = min(os.lseek(source.fd, offset, os.SEEK_HOLE), source.size)
        except OSError as exc:
            if exc.errno == errno.ENXIO:
                break
            if exc.errno not in (errno.EINVAL, errno.EOPNOTSUPP):
                raise
            end = source.size
        while offset < end:
            block = os.pread(source.fd, min(end - offset, 1024 ** 2), offset)
            if not block:
                raise ValueError("The source disk was truncated while copying.")
            if block.count(0) != len(block) and os.pwrite(target, block, offset) != len(block):
                raise OSError("Incomplete disk copy.")
            offset += len(block)
    after = os.fstat(source.fd)
    if (after.st_size != before.st_size or after.st_mtime_ns != before.st_mtime_ns
            or after.st_ctime_ns != before.st_ctime_ns or _identify(target, source.size) != source.kind):
        raise ValueError("The source disk changed while copying.")


def _publish(parent, staging, name):
    # Plain rename can replace an empty directory created during the copy.
    # Linux RENAME_NOREPLACE makes the final name reservation atomic.
    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, "renameat2"):
        raise OSError("Machine creation requires Linux renameat2.")
    if libc.renameat2(parent, os.fsencode(staging), parent, os.fsencode(name), 1) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), name)


@contextmanager
def create_machine(destination, source: Media, capacity: int) -> Iterator[Media]:
    """Publish a complete independent clone or blank install disk, then hold it."""
    path = Path(destination)
    if path.suffix != ".fission":
        raise ValueError("Choose a new directory ending in .fission.")
    _capacity(capacity)
    if source.persistent or fcntl.fcntl(source.fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY:
        raise ValueError("Choose a read-only source image.")
    if source.kind == "iso":
        if capacity % 1024**3:
            raise ValueError("Choose a whole number of GiB for an installation disk.")
        kind = "raw"
    else:
        if capacity != capacity_bytes(source) or source.size > capacity + QCOW_METADATA_BYTES:
            raise ValueError("The requested capacity does not match the source disk.")
        kind = source.kind

    with ExitStack() as held, _directory(path.parent) as parent:
        try:
            os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Choose a new machine directory. That name already exists.")
        with tempfile.TemporaryDirectory(prefix=".fission-", dir=f"/proc/self/fd/{parent}") as temp:
            staging = Path(temp).name
            directory = os.open(staging, _DIRECTORY | os.O_RDONLY, dir_fd=parent)
            held.callback(os.close, directory)
            _private(directory, directory=True)
            _lock(directory)
            fd = os.open(_DISKS[kind], _CREATE | os.O_RDWR, 0o600, dir_fd=directory)
            held.callback(os.close, fd)
            _lock(fd)
            if source.kind == "iso":
                os.ftruncate(fd, capacity)
            else:
                _copy_disk(source, fd)
            _private(fd)
            validate_disk(fd, kind, capacity)
            os.fsync(fd)
            marker = os.open(_MARKER, _CREATE | os.O_WRONLY, 0o600, dir_fd=directory)
            try:
                _private(marker)
                data = f"fission.machine.v1 {kind} {capacity}\n".encode("ascii")
                if os.write(marker, data) != len(data):
                    raise OSError("Incomplete machine descriptor.")
                os.fsync(marker)
            finally:
                os.close(marker)
            os.fsync(directory)
            _publish(parent, staging, path.name)
            os.fsync(parent)
        try:
            yield Media(fd, kind, capacity, persistent=True)
        finally:
            os.fsync(fd)
