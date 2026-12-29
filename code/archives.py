# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""A single compressed disk for transfers across filesystems. Never a live VM."""

from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
import zlib

from bundle import _capacity, _directory, _private, _publish, folder_path
from machine import Snapshot, _create_bundle, _digest, _version, open_machine, open_snapshot, verify_snapshot
from media import QCOW_METADATA_BYTES, validate_layout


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


def _output_access(fd, allow_shared):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or info.st_mode & 0o022):
        raise ValueError("Choose an archive location that other users cannot modify.")
    if not allow_shared and info.st_mode & 0o077:
        raise ValueError("This drive cannot keep the disk private. Use --allow-shared only on trusted storage. "
                         "The archive is unencrypted.")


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
    if before != _version(source.fd) or saved != _version(fd):
        raise ValueError("Disk or archive changed during creation.")
    _private(source.fd)
    return info


def create_archive(source, destination, *, allow_shared=False):
    """Export one locked machine or snapshot. Verify before reserving the final name."""
    path = Path(destination)
    if path.suffix.lower() != _SUFFIX:
        raise ValueError("Choose a new .fission-archive filename.")
    source = Path(source)
    snapshot = source.suffix == ".fission-snapshot" or (
        source.name == "snapshot.fission" and source.parent.suffix == ".fission-snapshot")
    opener = open_snapshot if snapshot else open_machine
    with opener(source) as disk, _directory(path.parent) as parent:
        folder_path(parent)
        try:
            os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Choose a new archive filename. That name already exists.")
        fd, temp = tempfile.mkstemp(prefix=".fission-transfer-", dir=f"/proc/self/fd/{parent}")
        staging = Path(temp).name
        try:
            _output_access(fd, allow_shared)
            info = _write_archive(disk, fd)
            _output_access(fd, allow_shared)
            if not os.path.samestat(os.fstat(fd), os.stat(staging, dir_fd=parent, follow_symlinks=False)):
                raise ValueError("Staged archive was replaced.")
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


def read_archive(path, *, destination=None):
    """Verify without a scratch disk or restore to one newly admitted private machine."""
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
    with os.fdopen(fd, "rb"):
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        before = _version(fd)
        archive = _header(fd)

        def unpack(target):
            _expand(fd, archive, target)
            if _version(fd) != before:
                raise ValueError("Archive changed during verification.")

        if destination is None:
            unpack(None)
        else:
            with _create_bundle(destination, archive, archive.kind, archive.capacity, unpack=unpack):
                pass
        return archive
