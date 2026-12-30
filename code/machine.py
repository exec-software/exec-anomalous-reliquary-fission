# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private Linux machines, their writable disks and per-machine firmware variables."""

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import tempfile
from typing import Iterator

from bundle import (_CREATE, _DIRECTORY, _DISKS, _MARKER, _SNAPSHOT, _capacity, _directory,
                    _file, _private, _publish, descriptor, folder_path)
from media import QCOW_METADATA_BYTES, Media, MediaChanged, _check_drive, _identify, check_source, validate_disk
from storage import admit_disk


_VARS = "uefi-vars.fd"


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _variables_at(directory, name=_VARS):
    try:
        return _identity(os.stat(name, dir_fd=directory, follow_symlinks=False))
    except FileNotFoundError:
        return None


@dataclass(frozen=True, kw_only=True)
class Machine(Media):
    """The directory never goes to QEMU. Pin the firmware choice during review."""

    directory: int
    variables: tuple | None = None


def default_firmware(media, modes):
    """An existing machine store wins only when the boot source supports it."""
    if isinstance(media, Machine) and media.variables is not None and "uefi" in modes:
        return "uefi"
    return modes[0]


@dataclass
class SavedVariables:
    directory: int
    fd: int
    name: str
    identity: tuple
    keep: bool

    def prepare_start(self):
        """Recheck after QEMU setup and publish a first store without replacement."""
        _private(self.directory, directory=True)
        if (_identity(_private(self.fd)) != self.identity
                or _variables_at(self.directory, self.name) != self.identity):
            raise ValueError("UEFI settings changed. Reopen the saved machine.")
        if self.name != _VARS:
            _publish(self.directory, self.name, _VARS)
            self.name = _VARS
            os.fsync(self.directory)
            self.identity = _identity(_private(self.fd))
            if _variables_at(self.directory) != self.identity:
                raise ValueError("UEFI settings changed during publication.")

    def finish(self):
        if self.keep:
            os.fsync(self.fd)
        else:
            # Never unlink a different file that took over the staging name.
            current = _variables_at(self.directory, self.name)
            if current and current[:2] == _identity(os.fstat(self.fd))[:2]:
                os.unlink(self.name, dir_fd=self.directory)
                os.fsync(self.directory)


def check_variables(machine, length):
    """Inspect the reviewed store without creating or changing a file."""
    _private(machine.directory, directory=True)
    if _variables_at(machine.directory) != machine.variables:
        raise ValueError("UEFI settings changed. Reopen the saved machine.")
    if machine.variables is not None:
        with _file(machine.directory, _VARS, os.O_RDONLY) as fd:
            if _identity(_private(fd)) != machine.variables or os.fstat(fd).st_size != length:
                raise ValueError("The saved UEFI settings do not match this firmware.")


@contextmanager
def saved_variables(machine, template):
    """Only a locked machine can supply a writable flash device."""
    if not isinstance(machine, Machine) or not machine.persistent:
        raise ValueError("Saved UEFI settings require a managed machine.")
    directory = machine.directory
    check_variables(machine, len(template))
    with ExitStack() as held:
        if machine.variables is None:
            fd, path = tempfile.mkstemp(dir=f"/proc/self/fd/{directory}", prefix=".uefi-")
            held.callback(os.close, fd)
            store = SavedVariables(directory, fd, Path(path).name, (), False)
            held.callback(store.finish)
            _private(fd)
            _lock(fd)
            if os.write(fd, template) != len(template):
                raise OSError("Incomplete UEFI variable store.")
            os.fsync(fd)
            store.identity = _identity(_private(fd))
        else:
            fd = held.enter_context(_file(directory, _VARS, os.O_RDWR))
            _lock(fd)
            if _identity(_private(fd)) != machine.variables:
                raise ValueError("UEFI settings changed. Reopen the saved machine.")
            store = SavedVariables(directory, fd, _VARS, machine.variables, True)
            held.callback(store.finish)
        yield store


@dataclass(frozen=True)
class Snapshot:
    """A pinned, read-only disk with a recorded capacity and file checksum."""

    fd: int
    kind: str
    size: int
    digest: str
    directory: int = -1


def capacity_bytes(source: Media) -> int:
    """Return virtual disk capacity. An optical source has no writable disk."""
    check_source(source)
    if source.kind == "iso":
        return 0
    if source.kind == "raw":
        return source.size
    if source.kind == "qcow2":
        value = os.pread(source.fd, 8, 24)
        if len(value) == 8:
            return int.from_bytes(value, "big")
    raise ValueError("Invalid source disk geometry.")


def _lock(fd, *, snapshot=False):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        label = "snapshot" if snapshot else "saved machine"
        raise ValueError(f"This {label} is already in use.") from None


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
        kind, capacity, digest = descriptor(directory, snapshot=snapshot)
        with _file(directory, _DISKS[kind], os.O_RDONLY if snapshot else os.O_RDWR) as fd:
            _lock(fd, snapshot=snapshot)
            _private(fd)
            validate_disk(fd, kind, capacity)
            yield directory, fd, kind, capacity, digest


@contextmanager
def open_machine(path) -> Iterator[Machine]:
    """Keep the directory and disk locked through the entire review and run."""
    with _open_bundle(path, snapshot=False) as (directory, fd, kind, capacity, _):
        try:
            yield Machine(fd, kind, capacity, persistent=True, directory=directory,
                          variables=_variables_at(directory))
        finally:
            os.fsync(fd)


@contextmanager
def open_snapshot(path) -> Iterator[Snapshot]:
    """Check format and geometry now. Verify the full checksum on restore."""
    with _open_bundle(path, snapshot=True) as fields:
        yield Snapshot(*fields[1:], directory=fields[0])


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
    changed = ValueError if managed else MediaChanged
    size = before[0]
    if (not managed and size != source.size) or size > source.size + QCOW_METADATA_BYTES:
        raise changed("The source disk changed before copying.")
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
                raise changed("The source disk was truncated while copying.")
            if block.count(0) != len(block) and os.pwrite(target, block, offset) != len(block):
                raise OSError("Incomplete disk copy.")
            offset += len(block)
    # A managed raw disk can be blank or contain a guest-written boot sector.
    if _version(source.fd) != before or (not managed and _identify(target, size) != source.kind):
        raise changed("The source disk changed while copying.")


@contextmanager
def create_machine(destination, source: Media, capacity: int, *, initialize=None) -> Iterator[Machine]:
    """Publish a complete independent clone or blank install disk, then hold it."""
    _capacity(capacity)
    available = capacity_bytes(source)
    if source.kind == "iso":
        if capacity % 1024**3:
            raise ValueError("Choose a whole number of GiB for an installation disk.")
        kind = "raw"
    else:
        if capacity != available or source.size > capacity + QCOW_METADATA_BYTES:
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
def _create_bundle(destination, source, kind, capacity, *, snapshot=False, initialize=None, unpack=None):
    path = Path(destination)
    suffix = ".fission-snapshot" if snapshot else ".fission"
    if path.suffix != suffix:
        raise ValueError(f"Choose a new directory ending in {suffix}.")
    with ExitStack() as held, _directory(path.parent) as parent:
        folder_path(parent)
        try:
            os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Choose a new directory. That name already exists.")
        with admit_disk(parent, capacity), \
                tempfile.TemporaryDirectory(prefix=".fission-", dir=f"/proc/self/fd/{parent}") as temp:
            staging = Path(temp).name
            directory = os.open(staging, _DIRECTORY | os.O_RDONLY, dir_fd=parent)
            held.callback(os.close, directory)
            _private(directory, directory=True)
            _lock(directory)
            fd = os.open(_DISKS[kind], _CREATE | os.O_RDWR, 0o600, dir_fd=directory)
            held.callback(os.close, fd)
            _lock(fd)
            if unpack is not None:
                # Stream directly into the quota-approved, unpublished disk.
                unpack(fd)
            elif source.kind == "iso":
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
                if isinstance(source, Snapshot) or unpack is not None:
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
            if isinstance(source, Media) and not source.persistent:
                check_source(source)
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
