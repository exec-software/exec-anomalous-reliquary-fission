# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""A single compressed disk for transfers across filesystems. Never a live VM."""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import fcntl
import hashlib
from io import FileIO
import os
from pathlib import Path
import re
import stat
import tempfile
import zlib

from bundle import _capacity, _directory, _private, _publish, folder_path
from machine import (Machine, Snapshot, _check_snapshot, _create_bundle, _digest, _version,
                     open_machine, open_snapshot, verify_snapshot)
from media import QCOW_METADATA_BYTES, _check_drive, validate_layout


_BLOCK = 1024 ** 2
_INPUT = 64 * 1024  # Bound copies of the compressed tail on highly sparse disks.
_TRAILER = hashlib.sha256().digest_size
_SUFFIX = ".fission-archive"
_HEADER = re.compile(rb"fission\.archive\.v1 (raw|qcow2) ([1-9][0-9]{0,10}) ([1-9][0-9]{0,10}) ([0-9a-f]{64})\n")


@dataclass(frozen=True)
class Archive:
    kind: str
    capacity: int
    length: int
    digest: str
    archive_bytes: int

    def header(self):
        return f"fission.archive.v1 {self.kind} {self.capacity} {self.length} {self.digest}\n".encode("ascii")


def _header(fd):
    fields = _HEADER.match(os.pread(fd, 128, 0))
    if not fields:
        raise ValueError("Invalid Fission disk archive header.")
    info = Archive(fields[1].decode(), int(fields[2]), int(fields[3]), fields[4].decode(), os.fstat(fd).st_size)
    _capacity(info.capacity)
    if (info.kind == "raw" and info.length != info.capacity
            or info.length > info.capacity + QCOW_METADATA_BYTES):
        raise ValueError("Archive length disagrees with the disk capacity.")
    # Allow deflate overhead even for small or incompressible disks.
    if not 0 < info.archive_bytes - fields.end() - _TRAILER <= info.length + info.length // 100 + 4096:
        raise ValueError("Invalid compressed disk length.")
    return info


def _expand(fd, info, target=None):
    """Check one complete stream. Limit each allocation even for an all-zero disk."""
    stream = zlib.decompressobj()
    digest = hashlib.sha256()
    prefix = bytearray()
    header = info.header()
    packed = hashlib.sha256(header)
    pos = len(header)
    end = info.archive_bytes - _TRAILER
    written = 0
    while not stream.eof:
        data = stream.unconsumed_tail
        if not data:
            data = os.pread(fd, min(_INPUT, end - pos), pos)
            if not data:
                raise ValueError("Truncated disk archive.")
            # Hash each input byte once, even when the inflater retains a tail.
            packed.update(data)
            pos += len(data)
        try:
            block = stream.decompress(data, min(_BLOCK, info.length - written + 1))
        except zlib.error as exc:
            raise ValueError("Damaged disk archive.") from exc
        if written + len(block) > info.length:
            raise ValueError("Archive expands beyond its declared length.")
        if info.kind == "qcow2" and len(prefix) < 2 * _BLOCK:
            prefix.extend(block[:2 * _BLOCK - len(prefix)])
        digest.update(block)
        if target is not None and block.count(0) != len(block):
            if os.pwrite(target, block, written) != len(block):
                raise OSError("Incomplete disk recovery.")
        written += len(block)
    if stream.unused_data or pos != end or written != info.length:
        raise ValueError("Extra or missing data in disk archive.")
    if os.pread(fd, _TRAILER, end) != packed.digest():
        raise ValueError("Archive file checksum mismatch.")
    if digest.hexdigest() != info.digest:
        raise ValueError("Archived disk checksum mismatch.")
    validate_layout(info.kind, info.capacity, written, lambda n, offset: prefix[offset:offset + n])
    if target is not None:
        os.ftruncate(target, written)


def _output_access(fd):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or info.st_mode & 0o022):
        raise ValueError("Choose an archive location that other users cannot modify.")
    return info.st_mode


def _check_export(disk):
    if isinstance(disk, Machine) and disk.persistent:
        _check_drive(disk)
    elif isinstance(disk, Snapshot):
        _check_snapshot(disk)
    else:
        raise ValueError("Choose a saved machine or a disk snapshot to archive.")
    _private(disk.directory, directory=True)


def _write_archive(source, fd):
    before = _version(source.fd)
    if isinstance(source, Snapshot):
        verify_snapshot(source)
        digest = source.digest
    else:
        digest = _digest(source.fd)
    header = Archive(source.kind, source.size, before[0], digest, 0).header()
    compressor = zlib.compressobj(level=1)
    packed = hashlib.sha256(header)
    with os.fdopen(fd, "wb", closefd=False) as output:
        output.write(header)
        pos = 0
        while pos < before[0]:
            block = os.pread(source.fd, min(_BLOCK, before[0] - pos), pos)
            if not block:
                raise ValueError("Disk truncated during archive creation.")
            data = compressor.compress(block)
            packed.update(data)
            output.write(data)
            pos += len(block)
        data = compressor.flush()
        packed.update(data)
        output.write(data)
        output.write(packed.digest())
    os.fsync(fd)
    saved = _version(fd)
    info = _header(fd)
    if info.header() != header:
        raise ValueError("Archive header changed during creation.")
    _expand(fd, info)
    if before != _version(source.fd) or saved != _version(fd) or os.pread(fd, len(header), 0) != header:
        raise ValueError("Disk or archive changed during creation.")
    _private(source.fd)
    return info


def create_archive(source, destination, *, allow_shared=False):
    """Export one locked machine or snapshot. Verify before reserving the final name."""
    source = Path(source)
    snapshot = source.suffix == ".fission-snapshot" or (
        source.name == "snapshot.fission" and source.parent.suffix == ".fission-snapshot")
    opener = open_snapshot if snapshot else open_machine
    with opener(source) as disk:
        return export_archive(disk, destination, allow_shared=allow_shared)


def export_archive(disk, destination, *, confirm_shared=None, progress=None, recheck=None, allow_shared=False):
    """Keep the reviewed disk and the empty output pinned across any consent dialog."""
    path = Path(destination)
    if path.suffix.lower() != _SUFFIX:
        raise ValueError("Choose a new .fission-archive filename.")
    _check_export(disk)
    source_version = _version(disk.fd)
    with _directory(path.parent) as parent:
        location = folder_path(parent)
        try:
            os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Choose a new archive filename. That name already exists.")
        fd, temp = tempfile.mkstemp(prefix=".fission-transfer-", dir=f"/proc/self/fd/{parent}")
        staging = Path(temp).name
        try:
            mode = _output_access(fd)
            empty = _version(fd)
            if mode & 0o044 and not allow_shared:
                if confirm_shared is None:
                    raise ValueError("This drive cannot keep the disk private. Use --allow-shared only on "
                                     "trusted storage. The archive is unencrypted.")
                if confirm_shared(destination) is not True:
                    return None

            def check_transfer():
                _check_export(disk)
                if source_version != _version(disk.fd):
                    raise ValueError("Disk changed during archive creation.")
                if folder_path(parent) != location or _output_access(fd) != mode:
                    raise ValueError("The archive destination changed.")
                if not os.path.samestat(os.fstat(fd), os.stat(staging, dir_fd=parent, follow_symlinks=False)):
                    raise ValueError("Staged archive was replaced.")

            with progress("Compressing and checking the disk archive…") if progress else nullcontext():
                if recheck:
                    recheck()
                check_transfer()
                if _version(fd) != empty:
                    raise ValueError("Staged archive changed before export.")
                info = _write_archive(disk, fd)
                check_transfer()
                _publish(parent, staging, path.name)
                os.fsync(parent)
                return info
        finally:
            try:
                if os.path.samestat(os.fstat(fd), os.stat(staging, dir_fd=parent, follow_symlinks=False)):
                    os.unlink(staging, dir_fd=parent)
            except FileNotFoundError:
                pass
            finally:
                os.close(fd)


@dataclass(frozen=True)
class ArchiveSelection:
    """Keep the open file object so reusing a descriptor cannot revive a closed review."""

    owner: FileIO
    info: Archive
    version: tuple

    @property
    def fd(self):
        if self.owner.closed:
            raise ValueError("Choose the archive again. Its review has expired.")
        return self.owner.fileno()

    @property
    def kind(self):
        return self.info.kind

    @property
    def size(self):
        return self.info.capacity

    @property
    def digest(self):
        return self.info.digest

    @property
    def archive_bytes(self):
        return self.info.archive_bytes

    def recheck(self):
        # Removable filesystems can assign the same timestamp to two writes.
        # The inflater hashes the recorded header, so also check the actual bytes.
        header = self.info.header()
        if (_version(self.fd) != self.version or os.fstat(self.fd).st_nlink != 1
                or os.pread(self.fd, len(header), 0) != header):
            raise ValueError("Archive changed during verification. Choose it again.")

    def unpack(self, target):
        self.recheck()
        _expand(self.fd, self.info, target)
        self.recheck()


@contextmanager
def open_archive(path):
    """Pin the archive and its recorded details. Full verification happens on check or restore."""
    path = Path(path)
    if path.suffix.lower() != _SUFFIX:
        raise ValueError("Choose a .fission-archive file.")
    with _directory(path.parent) as parent:
        ref = os.open(path.name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        try:
            info = os.fstat(ref)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Choose a regular disk archive without links.")
            fd = os.open(f"/proc/self/fd/{ref}", os.O_RDONLY | os.O_CLOEXEC)
        finally:
            os.close(ref)
    with os.fdopen(fd, "rb", buffering=0) as owner:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        before = _version(fd)
        selection = ArchiveSelection(owner, _header(fd), before)
        selection.recheck()
        yield selection


def verify_archive(selection):
    """Verify both checksums without staging a scratch disk."""
    selection.unpack(None)
    return selection.info


@contextmanager
def restore_archive(destination, selection):
    """Publish a verified private machine and keep it locked for its own setup review."""
    selection.recheck()
    with _create_bundle(destination, selection, selection.kind, selection.size, unpack=selection.unpack,
                        initialize=lambda machine: selection.recheck()) as (directory, fd, _):
        yield Machine(fd, selection.kind, selection.size, persistent=True, directory=directory)


def read_archive(path, *, destination=None):
    """Verify without a scratch disk or restore to one newly admitted private machine."""
    with open_archive(path) as selection:
        if destination is None:
            return verify_archive(selection)
        with restore_archive(destination, selection):
            return selection.info
