# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Folder capacity accounting for independent machines and offline snapshots."""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import fcntl
import os
from pathlib import Path
import re
import tempfile

from bundle import _DIRECTORY, _DISKS, _directory, _file, _private, _publish, descriptor, folder_path


GIB = 1024 ** 3
MAX_GIB = 65536
_POLICY = ".fission-quota"


class StorageError(ValueError):
    """An operator can choose a different destination or retry after review."""


@dataclass(frozen=True)
class Usage:
    machines: int
    snapshots: int
    machine_bytes: int
    snapshot_bytes: int
    limit_gib: int
    # Unrelated filesystem activity must not invalidate a reviewed limit.
    available_bytes: int = field(compare=False)

    @property
    def used(self):
        return self.machine_bytes + self.snapshot_bytes

    def summary(self):
        def amount(size):
            parts = []
            unit = 1024 ** 5
            for name in ("PiB", "TiB", "GiB", "MiB", "KiB", "B"):
                count, size = divmod(size, unit)
                if count:
                    parts.append(f"{count} {name}")
                    if len(parts) == 2:
                        break
                unit //= 1024
            return " ".join(parts or ["0 B"]) + ("+" if size else "")

        lines = [f"Machines   {self.machines:>6}  {amount(self.machine_bytes)}",
                 f"Snapshots  {self.snapshots:>6}  {amount(self.snapshot_bytes)}",
                 f"Virtual capacity   {amount(self.used)}"]
        if self.limit_gib:
            difference = self.limit_gib * GIB - self.used
            label = "over" if difference < 0 else "remaining"
            lines.append(f"Folder limit       {self.limit_gib} GiB ({amount(abs(difference))} {label})")
        else:
            lines.append("Folder limit       Off")
        lines.append(f"Filesystem free    {amount(self.available_bytes)}")
        return "\n".join(lines)

    def details(self):
        limit = self.limit_gib * GIB or None
        return dict(machines=self.machines, snapshots=self.snapshots, machine_bytes=self.machine_bytes,
                    snapshot_bytes=self.snapshot_bytes, used_bytes=self.used, available_bytes=self.available_bytes,
                    limit_bytes=limit, remaining_bytes=None if limit is None else max(0, limit - self.used),
                    over_limit=limit is not None and self.used > limit)


def _read_limit(parent):
    try:
        with _file(parent, _POLICY, os.O_RDONLY) as fd:
            match = re.fullmatch(rb"fission\.quota\.v1 ([1-9][0-9]{0,4})\n", os.pread(fd, 64, 0))
    except FileNotFoundError:
        return 0
    except (ValueError, OSError) as exc:
        raise StorageError("Check ownership and access to the folder's .fission-quota file.") from exc
    if not match or int(match[1]) > MAX_GIB:
        raise StorageError("Invalid .fission-quota file. Check the folder before changing its limit.")
    return int(match[1])


def _write_limit(parent, current, limit):
    if os.fstat(parent).st_uid != os.geteuid():
        raise StorageError("Choose a folder you own to change its storage limit.")
    if not limit:
        os.unlink(_POLICY, dir_fd=parent)
    else:
        data = f"fission.quota.v1 {limit}\n".encode("ascii")
        fd, path = tempfile.mkstemp(dir=f"/proc/self/fd/{parent}", prefix=".quota-")
        name = Path(path).name
        try:
            with os.fdopen(fd, "wb") as stream:
                _private(fd)
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            if current:
                os.replace(name, _POLICY, src_dir_fd=parent, dst_dir_fd=parent)
            else:
                _publish(parent, name, _POLICY)
        finally:
            Path(path).unlink(missing_ok=True)
    os.fsync(parent)


def _measure(parent, name, snapshot):
    # Disk geometry is stable for a running guest. Do not take its lock,
    # read guest sectors or insist that a live qcow2 header is marked clean.
    folder = os.open(name, _DIRECTORY | os.O_RDONLY, dir_fd=parent)
    try:
        _private(folder, directory=True)
        disk = descriptor(folder, snapshot=snapshot)
        with _file(folder, _DISKS[disk.kind], os.O_RDONLY) as fd:
            if disk.kind == "raw":
                actual = os.fstat(fd).st_size
            else:
                header = os.pread(fd, 32, 0)
                if len(header) != 32 or not header.startswith(b"QFI\xfb"):
                    raise StorageError("Invalid qcow2 header.")
                actual = int.from_bytes(header[24:32], "big")
            if actual != disk.capacity:
                raise StorageError("The disk capacity disagrees with its descriptor.")
        return disk.capacity
    finally:
        os.close(folder)


def _scan(parent, limit):
    machines = snapshots = disks = copies = 0
    with os.scandir(parent) as entries:
        for entry in entries:
            suffix = Path(entry.name).suffix
            if suffix not in (".fission", ".fission-snapshot"):
                continue
            try:
                if suffix == ".fission":
                    disks += _measure(parent, entry.name, False)
                    machines += 1
                else:
                    copies += _measure(parent, entry.name, True)
                    snapshots += 1
            except (OSError, ValueError) as exc:
                raise StorageError(f"Cannot measure {ascii(entry.name)}. Check its descriptor and disk.") from exc
    fs = os.fstatvfs(parent)
    return Usage(machines, snapshots, disks, copies, limit, max(0, fs.f_bavail) * fs.f_frsize)


@contextmanager
def _locked(parent, *, admission=False):
    # Concurrent unmetered copies may proceed together. A policy edit
    # conflicts with all such publications. Re-read after a lock upgrade.
    def acquire(mode):
        try:
            fcntl.flock(parent, mode | fcntl.LOCK_NB)
        except BlockingIOError:
            raise StorageError("This folder has a storage operation in progress. Try again.") from None

    acquire(fcntl.LOCK_SH if admission else fcntl.LOCK_EX)
    try:
        limit = _read_limit(parent)
        if admission and limit:
            acquire(fcntl.LOCK_EX)
            limit = _read_limit(parent)
        yield limit
    finally:
        fcntl.flock(parent, fcntl.LOCK_UN)


@contextmanager
def admit_disk(parent, capacity):
    """Hold the decision through publication, never through a guest session."""
    with _locked(parent, admission=True) as limit:
        if limit:
            usage = _scan(parent, limit)
            if usage.used + capacity > limit * GIB:
                raise StorageError(f"This disk would exceed the folder's {limit} GiB storage limit. "
                                   "Choose another folder or increase the limit.")
        yield


def folder_usage(parent, *, limit_gib=None, reviewed=None):
    """None inspects, zero clears and positive whole GiB configure a limit."""
    if limit_gib is not None and (type(limit_gib) is not int or not 0 <= limit_gib <= MAX_GIB):
        raise StorageError("Choose a storage limit of 1 to 65536 whole GiB or clear it.")
    folder_path(parent)
    with _locked(parent) as current:
        usage = _scan(parent, current)
        if reviewed is not None and usage != reviewed:
            raise StorageError("Folder usage or the limit changed. Review the folder again.")
        if limit_gib is None:
            return usage
        if limit_gib and usage.used > limit_gib * GIB:
            minimum = (usage.used + GIB - 1) // GIB
            raise StorageError(f"Existing disks require at least {minimum} GiB. Choose a higher limit.")
        if current != limit_gib:
            _write_limit(parent, current, limit_gib)
        return replace(usage, limit_gib=limit_gib)


def storage(path, limit_gib=None):
    with _directory(Path(path)) as parent:
        return folder_usage(parent, limit_gib=limit_gib)


@contextmanager
def enclosing_folder(directory):
    """Keep the selected bundle's parent pinned while the operator reviews it."""
    parent = os.open("..", _DIRECTORY | os.O_RDONLY, dir_fd=directory)
    try:
        yield parent
    finally:
        os.close(parent)
