# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private Linux machine directories. Only the managed disk is writable by QEMU."""

from contextlib import contextmanager, ExitStack
import ctypes
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Iterator

from media import MAX_DISK_BYTES, QCOW_METADATA_BYTES, Media, _check_drive, _identify, validate_disk


_MARKER = "machine.fission"
_SNAPSHOT = "snapshot.fission"
_DISKS = {"raw": "disk.img", "qcow2": "disk.qcow2"}
_DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_CREATE = os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


@dataclass(frozen=True, kw_only=True)
class Machine(Media):
    """The host retains the locked directory. Only the disk goes to QEMU."""

    directory: int


@dataclass(frozen=True)
class Snapshot:
    """A pinned, read-only disk with a recorded capacity and file checksum."""

    fd: int
    kind: str
    size: int
    digest: str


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


def _lock(fd, *, snapshot=False):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        label = "snapshot" if snapshot else "saved machine"
        raise ValueError(f"This {label} is already in use.") from None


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
def _open_bundle(path, *, snapshot):
    path = Path(path)
    name = _SNAPSHOT if snapshot else _MARKER
    suffix = ".fission-snapshot" if snapshot else ".fission"
    if path.name == name and not stat.S_ISDIR(path.lstat().st_mode):
        path = path.parent
    if path.suffix != suffix:
        raise ValueError(f"Select a {suffix} directory or its {name} file.")
    with _directory(path) as directory:
        _private(directory, directory=True)
        _lock(directory, snapshot=snapshot)
        with _file(directory, name, os.O_RDONLY) as marker:
            pattern = (rb"fission\.snapshot\.v1 (raw|qcow2) ([1-9][0-9]{0,10}) ([0-9a-f]{64})\n" if snapshot
                       else rb"fission\.machine\.v1 (raw|qcow2) ([1-9][0-9]{0,10})\n")
            match = re.fullmatch(pattern, os.pread(marker, 128, 0))
        if match is None:
            raise ValueError(f"Unknown or malformed {name} descriptor.")
        kind = match[1].decode("ascii")
        capacity = int(match[2])
        _capacity(capacity)
        with _file(directory, _DISKS[kind], os.O_RDONLY if snapshot else os.O_RDWR) as fd:
            _lock(fd, snapshot=snapshot)
            _private(fd)
            validate_disk(fd, kind, capacity)
            yield directory, fd, kind, capacity, match[3].decode("ascii") if snapshot else None


@contextmanager
def open_machine(path) -> Iterator[Machine]:
    """Keep the directory and disk locked through the entire review and run."""
    with _open_bundle(path, snapshot=False) as (directory, fd, kind, capacity, _):
        try:
            yield Machine(fd, kind, capacity, persistent=True, directory=directory)
        finally:
            os.fsync(fd)


@contextmanager
def open_snapshot(path) -> Iterator[Snapshot]:
    """Check format and geometry now. Verify the full checksum on restore."""
    with _open_bundle(path, snapshot=True) as fields:
        yield Snapshot(*fields[1:])


def _version(fd):
    info = os.fstat(fd)
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _digest(fd):
    # Include holes as zeroes so copying to a different filesystem preserves
    # the checksum. A qcow2 file can be much shorter than its virtual disk.
    before = _version(fd)
    digest = hashlib.sha256()
    offset = 0
    while offset < before[0]:
        block = os.pread(fd, min(before[0] - offset, 1024 ** 2), offset)
        if not block:
            raise ValueError("Disk truncated during checksum verification.")
        digest.update(block)
        offset += len(block)
    if _version(fd) != before:
        raise ValueError("Disk changed during checksum verification.")
    return digest.hexdigest()


def _check_snapshot(snapshot):
    if (not isinstance(snapshot, Snapshot)
            or fcntl.fcntl(snapshot.fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY):
        raise ValueError("Choose a read-only snapshot.")
    _private(snapshot.fd)
    validate_disk(snapshot.fd, snapshot.kind, snapshot.size)


def _verify(fd, expected):
    if _digest(fd) != expected:
        raise ValueError("Snapshot checksum mismatch. The disk may be damaged.")


def verify_snapshot(snapshot: Snapshot) -> None:
    """Check the complete snapshot disk without creating a machine."""
    _check_snapshot(snapshot)
    _verify(snapshot.fd, snapshot.digest)


def _copy_disk(source, target):
    before = _version(source.fd)
    managed = isinstance(source, Snapshot) or source.persistent
    size = before[0]
    if (not managed and size != source.size) or size > source.size + QCOW_METADATA_BYTES:
        raise ValueError("The source disk changed before copying.")
    # Skip holes. Filesystems without extent lookups can still produce a
    # sparse destination by skipping chunks that contain only zeroes.
    os.ftruncate(target, size)
    offset = 0
    while offset < size:
        try:
            offset = os.lseek(source.fd, offset, os.SEEK_DATA)
            end = min(os.lseek(source.fd, offset, os.SEEK_HOLE), size)
        except OSError as exc:
            if exc.errno == errno.ENXIO:
                break
            if exc.errno not in (errno.EINVAL, errno.EOPNOTSUPP):
                raise
            end = size
        while offset < end:
            block = os.pread(source.fd, min(end - offset, 1024 ** 2), offset)
            if not block:
                raise ValueError("The source disk was truncated while copying.")
            if block.count(0) != len(block) and os.pwrite(target, block, offset) != len(block):
                raise OSError("Incomplete disk copy.")
            offset += len(block)
    # A managed raw disk can be blank or contain a guest-written boot sector.
    if _version(source.fd) != before or (not managed and _identify(target, size) != source.kind):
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
def create_machine(destination, source: Media, capacity: int, *, initialize=None) -> Iterator[Machine]:
    """Publish a complete independent clone or blank install disk, then hold it."""
    _capacity(capacity)
    if (not isinstance(source, Media) or source.persistent
            or fcntl.fcntl(source.fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY):
        raise ValueError("Choose a read-only source image.")
    if source.kind == "iso":
        if capacity % 1024**3:
            raise ValueError("Choose a whole number of GiB for an installation disk.")
        kind = "raw"
    else:
        if capacity != capacity_bytes(source) or source.size > capacity + QCOW_METADATA_BYTES:
            raise ValueError("The requested capacity does not match the source disk.")
        kind = source.kind

    with _create_bundle(destination, source, kind, capacity, initialize=initialize) as (directory, fd, _):
        yield Machine(fd, kind, capacity, persistent=True, directory=directory)


def create_snapshot(destination, source: Media) -> str:
    """Copy an exclusively held saved machine to a new offline snapshot."""
    if not isinstance(source, Media) or not source.persistent:
        raise ValueError("Choose a saved machine to snapshot.")
    _check_drive(source)
    with _create_bundle(destination, source, source.kind, source.size, snapshot=True) as (_, _, digest):
        return digest


@contextmanager
def restore_snapshot(destination, snapshot: Snapshot) -> Iterator[Machine]:
    """Verify the restored copy before publishing it as a new machine."""
    _check_snapshot(snapshot)
    with _create_bundle(destination, snapshot, snapshot.kind, snapshot.size) as (directory, fd, _):
        yield Machine(fd, snapshot.kind, snapshot.size, persistent=True, directory=directory)


@contextmanager
def _create_bundle(destination, source, kind, capacity, *, snapshot=False, initialize=None):
    path = Path(destination)
    suffix = ".fission-snapshot" if snapshot else ".fission"
    if path.suffix != suffix:
        raise ValueError(f"Choose a new directory ending in {suffix}.")
    with ExitStack() as held, _directory(path.parent) as parent:
        # Check the pinned parent so relative paths from inside an existing
        # machine or snapshot cannot nest one bundle within another.
        location = Path(os.readlink(f"/proc/self/fd/{parent}"))
        if any(part.endswith((".fission", ".fission-snapshot")) for part in location.parts):
            raise ValueError("Choose a location outside the machine or snapshot folder.")
        try:
            os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Choose a new directory. That name already exists.")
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
            digest = None
            if snapshot:
                # Check the bytes on both sides of the copy. Recording only
                # the target's digest would bless a faulty write.
                digest = _digest(source.fd)
                _verify(fd, digest)
                data = f"fission.snapshot.v1 {kind} {capacity} {digest}\n".encode("ascii")
            else:
                if isinstance(source, Snapshot):
                    _verify(fd, source.digest)
                data = f"fission.machine.v1 {kind} {capacity}\n".encode("ascii")
            name = _SNAPSHOT if snapshot else _MARKER
            marker = os.open(name, _CREATE | os.O_WRONLY, 0o600, dir_fd=directory)
            try:
                _private(marker)
                if os.write(marker, data) != len(data):
                    raise OSError(f"Incomplete {name} descriptor.")
                os.fsync(marker)
            finally:
                os.close(marker)
            # Publish an opted-in profile and its new disk together. A
            # failed settings write must not reserve the chosen name.
            if initialize is not None:
                initialize(Machine(fd, kind, capacity, persistent=True, directory=directory))
            os.fsync(directory)
            _publish(parent, staging, path.name)
            os.fsync(parent)
        try:
            yield directory, fd, digest
        finally:
            if not snapshot:
                os.fsync(fd)


def _check_preferences(folder):
    for name in ("settings.bin", "settings.lock"):
        with _file(folder, name, os.O_RDONLY):
            pass


@contextmanager
def preferences_directory(machine: Machine, *, create=False):
    """Pin just this machine's Dimension store. Publish a first save atomically."""
    if not isinstance(machine, Machine):
        raise ValueError("Resource defaults require a saved machine.")
    parent = machine.directory
    _private(parent, directory=True)
    name = "preferences"
    with ExitStack() as held:
        if create:
            path = held.enter_context(tempfile.TemporaryDirectory(prefix=".settings-", dir=f"/proc/self/fd/{parent}"))
            name = Path(path).name
        try:
            folder = os.open(name, _DIRECTORY | os.O_RDONLY, dir_fd=parent)
        except FileNotFoundError:
            if create:
                raise
            yield None
            return
        held.callback(os.close, folder)
        _private(folder, directory=True)
        if not create:
            _check_preferences(folder)
        yield folder
        if create:
            _check_preferences(folder)
            os.fsync(folder)
            _publish(parent, name, "preferences")
            os.fsync(parent)
