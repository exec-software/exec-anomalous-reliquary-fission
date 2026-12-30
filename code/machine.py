# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private Linux machines, their writable disks and per-machine firmware variables."""

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, replace
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
from typing import Iterator

from bundle import (Descriptor, _CREATE, _DIRECTORY, _DISKS, _MARKER, _SNAPSHOT, _capacity,
                    _directory, _file, _private, _publish, _variables_size, descriptor, folder_path)
from media import QCOW_METADATA_BYTES, Media, MediaChanged, _check_drive, _identify, check_source, validate_disk
from storage import StorageError, admit_disk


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

    @property
    def variables_size(self):
        return self.variables[2] if self.variables is not None else 0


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
    """A pinned read-only disk and, for v2, a separately measured firmware store."""

    fd: int
    kind: str
    size: int
    digest: str
    directory: int = -1
    variables_size: int = 0
    variables_digest: str = ""
    variables: tuple | None = None


def check_backup_variables(source):
    """Bind presence as well as identity to the locked machine or snapshot."""
    _private(source.directory, directory=True)
    if _variables_at(source.directory) != source.variables:
        raise ValueError("UEFI settings changed. Reopen the machine or snapshot.")
    if source.variables is not None:
        _variables_size(source.variables_size)
        if source.variables[2] != source.variables_size:
            raise ValueError("Snapshot UEFI settings length mismatch.")
    elif source.variables_size:
        raise ValueError("Snapshot UEFI settings are missing.")


def backup_variables(source):
    """Read a single bounded store. Offline copies never consult host firmware."""
    check_backup_variables(source)
    if source.variables is None:
        return b""
    with _file(source.directory, _VARS, os.O_RDONLY) as fd:
        _lock(fd, snapshot=isinstance(source, Snapshot))
        if _identity(_private(fd)) != source.variables:
            raise ValueError("UEFI settings changed before copying.")
        data = os.pread(fd, source.variables_size, 0)
        if len(data) != source.variables_size or _identity(_private(fd)) != source.variables:
            raise ValueError("UEFI settings changed while copying.")
        check_backup_variables(source)
    if isinstance(source, Snapshot) and hashlib.sha256(data).hexdigest() != source.variables_digest:
        raise ValueError("Snapshot UEFI settings checksum mismatch.")
    return data


def _write_variables(directory, data):
    _variables_size(len(data))
    fd = os.open(_VARS, _CREATE | os.O_RDWR, 0o600, dir_fd=directory)
    try:
        if os.write(fd, data) != len(data):
            raise OSError("Incomplete copy of UEFI settings.")
        os.fsync(fd)
        if _private(fd).st_size != len(data) or os.pread(fd, len(data), 0) != data:
            raise ValueError("Copied UEFI settings do not match the original.")
        return _identity(_private(fd))
    finally:
        os.close(fd)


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


def _check_machine_files(machine):
    directory = machine.directory
    if descriptor(directory, snapshot=False) != Descriptor(machine.kind, machine.size):
        raise ValueError("The saved machine descriptor changed during installation.")
    disk = _check_drive(machine)
    if not os.path.samestat(disk, os.stat(_DISKS[machine.kind], dir_fd=directory, follow_symlinks=False)):
        raise ValueError("The saved disk was replaced during installation.")


def after_install(machine: Machine, store: SavedVariables | None) -> Machine:
    """Refresh a stopped guest for disk review while its launch descriptors are still held."""
    if not isinstance(machine, Machine) or not machine.persistent:
        raise ValueError("Choose a saved machine to review.")
    directory = machine.directory
    _private(directory, directory=True)
    _lock(directory)
    _lock(machine.fd)
    os.fsync(machine.fd)
    _check_machine_files(machine)
    if store is None:
        check_variables(machine, machine.variables_size)
        return machine
    if (store.directory != directory or store.name != _VARS or not store.keep
            or (machine.variables is not None and store.identity != machine.variables)):
        raise ValueError("The UEFI settings do not belong to this installation.")
    _lock(store.fd)
    os.fsync(store.fd)
    # Firmware writes change timestamps. The published device, inode and
    # length must still match the flash file handed to this guest.
    current = _identity(_private(store.fd))
    if current[:3] != store.identity[:3] or _variables_at(directory) != current:
        raise ValueError("UEFI settings changed. Reopen the saved machine.")
    return replace(machine, variables=current)


def _bundle_path(path, *, snapshot):
    path = Path(path)
    name = _SNAPSHOT if snapshot else _MARKER
    suffix = ".fission-snapshot" if snapshot else ".fission"
    if path.name == name and not stat.S_ISDIR(path.lstat().st_mode):
        path = path.parent
    if path.suffix != suffix:
        raise ValueError(f"Select a {suffix} directory or its {name} file.")
    return path


def check_machine_path(machine: Machine, path) -> None:
    """The name displayed in setup must still refer to the held installer target."""
    with _directory(_bundle_path(path, snapshot=False)) as directory:
        if not os.path.samestat(_private(machine.directory, directory=True), os.fstat(directory)):
            raise ValueError("The saved machine was moved or replaced. Reopen it before starting.")
        _check_machine_files(machine)


@contextmanager
def _open_bundle(path, *, snapshot):
    with _directory(_bundle_path(path, snapshot=snapshot)) as directory:
        _private(directory, directory=True)
        _lock(directory, snapshot=snapshot)
        details = descriptor(directory, snapshot=snapshot)
        with _file(directory, _DISKS[details.kind], os.O_RDONLY if snapshot else os.O_RDWR) as fd:
            _lock(fd, snapshot=snapshot)
            _private(fd)
            validate_disk(fd, details.kind, details.capacity)
            yield directory, fd, details


@contextmanager
def open_machine(path) -> Iterator[Machine]:
    """Keep the directory and disk locked through the entire review and run."""
    with _open_bundle(path, snapshot=False) as (directory, fd, details):
        try:
            yield Machine(fd, details.kind, details.capacity, persistent=True, directory=directory,
                          variables=_variables_at(directory))
        finally:
            os.fsync(fd)


@contextmanager
def open_snapshot(path) -> Iterator[Snapshot]:
    """Check format and geometry now. Verify the full checksum on restore."""
    with _open_bundle(path, snapshot=True) as (directory, fd, details):
        snapshot = Snapshot(fd, details.kind, details.capacity, details.digest, directory,
                            details.variables_size, details.variables_digest, _variables_at(directory))
        check_backup_variables(snapshot)
        if snapshot.variables is not None:
            with _file(directory, _VARS, os.O_RDONLY) as store:
                if _identity(_private(store)) != snapshot.variables:
                    raise ValueError("Snapshot UEFI settings changed.")
        yield snapshot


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


def verify_snapshot(snapshot: Snapshot) -> bytes:
    """Check both payloads and return any verified firmware for archive export."""
    _check_snapshot(snapshot)
    _verify(snapshot.fd, snapshot.digest)
    return backup_variables(snapshot)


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


def _blank_qcow2(fd, capacity):
    """Format only the new, quota-approved file. No source or folder reaches qemu-img."""
    tool = shutil.which("qemu-img")
    if not tool:
        raise StorageError("Install qemu-img to create a qcow2 disk, or choose raw.")
    path = f"/proc/self/fd/{fd}"

    def run(action, *args):
        try:
            subprocess.run([tool, action, "-q", "-f", "qcow2", path, *args], pass_fds=(fd,),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            raise StorageError(f"Could not {action} the new qcow2 disk. Check free space and qemu-img.") from exc

    run("create", str(capacity))
    try:
        _private(fd)
        validate_disk(fd, "qcow2", capacity)
    except (OSError, ValueError) as exc:
        raise StorageError("qemu-img did not create a usable private qcow2 disk. Check the tool or choose raw.") from exc
    run("check")


@contextmanager
def create_machine(destination, source: Media, capacity: int, *, disk_format=None, initialize=None) -> Iterator[Machine]:
    """Publish a complete independent clone or blank install disk, then hold it."""
    _capacity(capacity)
    available = capacity_bytes(source)
    if source.kind == "iso":
        if capacity % 1024**3:
            raise ValueError("Choose a whole number of GiB for an installation disk.")
        kind = "raw" if disk_format is None else disk_format
        if kind not in ("raw", "qcow2"):
            raise ValueError("Choose raw or qcow2 for the new installation disk.")
    else:
        if disk_format is not None:
            raise ValueError("Only an ISO can select a new disk format.")
        if capacity != available or source.size > capacity + QCOW_METADATA_BYTES:
            raise ValueError("The requested capacity does not match the source disk.")
        kind = source.kind

    with _create_bundle(destination, source, kind, capacity, initialize=initialize) as (machine, _):
        yield machine


def create_snapshot(destination, source: Media) -> str:
    """Copy an exclusively held saved machine to a new offline snapshot."""
    if not isinstance(source, Machine) or not source.persistent:
        raise ValueError("Choose a saved machine to snapshot.")
    _check_drive(source)
    with _create_bundle(destination, source, source.kind, source.size, snapshot=True) as (_, digest):
        return digest


@contextmanager
def restore_snapshot(destination, snapshot: Snapshot) -> Iterator[Machine]:
    """Verify the restored copy before publishing it as a new machine."""
    _check_snapshot(snapshot)
    with _create_bundle(destination, snapshot, snapshot.kind, snapshot.size) as (machine, _):
        yield machine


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
            copying = snapshot or isinstance(source, Snapshot)
            if copying:
                version = _version(source.fd)
                variables = backup_variables(source)
            else:
                variables = b""
            if unpack is not None:
                # Stream directly into the quota-approved, unpublished disk.
                variables = unpack(fd)
            elif source.kind == "iso":
                if kind == "qcow2":
                    _blank_qcow2(fd, capacity)
                else:
                    os.ftruncate(fd, capacity)
            else:
                _copy_disk(source, fd)
            _private(fd)
            validate_disk(fd, kind, capacity)
            os.fsync(fd)
            identity = _write_variables(directory, variables) if variables else None
            digest = None
            if snapshot:
                # Check the bytes on both sides of the copy. Recording only
                # the target's digest would bless a faulty write.
                digest = _digest(source.fd)
                _verify(fd, digest)
                checksum = hashlib.sha256(variables).hexdigest() if variables else ""
                data = Descriptor(kind, capacity, digest, len(variables), checksum).encode()
            else:
                if isinstance(source, Snapshot) or unpack is not None:
                    _verify(fd, source.digest)
                data = Descriptor(kind, capacity).encode()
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
            # Retain the staged identity through the first setup review.
            machine = Machine(fd, kind, capacity, persistent=True, directory=directory, variables=identity)
            if initialize is not None:
                initialize(machine)
            os.fsync(directory)
            if _variables_at(directory) != identity:
                raise ValueError("Recovered UEFI settings changed before publication.")
            if not os.path.samestat(_private(fd), os.stat(_DISKS[kind], dir_fd=directory, follow_symlinks=False)):
                raise ValueError("The staged disk was replaced before publication.")
            if copying:
                check_backup_variables(source)
                if version != _version(source.fd):
                    raise ValueError("Disk changed during backup or recovery.")
            if isinstance(source, Media) and not source.persistent:
                check_source(source)
            _publish(parent, staging, path.name)
            os.fsync(parent)
        try:
            yield machine, digest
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
