# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""A bounded, non-recursive view of one operator-selected Linux folder."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path

from archives import open_archive
from bundle import Descriptor, _DISKS, _MARKER, _SNAPSHOT, _directory, descriptor, folder_path
from machine import open_machine, open_snapshot


_MAX_ROWS = 256
_OPENERS = {"machine": open_machine, "snapshot": open_snapshot, "archive": open_archive}
_CHANGED = "The selected item changed. Refresh the library and choose it again."


@dataclass(frozen=True, eq=False)
class Row:
    """Only the original row object from the latest scan can select an item."""

    name: str
    category: str
    kind: str
    capacity: int
    state: str


def _category(name):
    suffix = Path(name).suffix
    if suffix == ".fission":
        return "machine"
    if suffix == ".fission-snapshot":
        return "snapshot"
    if suffix.lower() == ".fission-archive":
        return "archive"
    return None


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _entry(parent, name, fd):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if _stamp(info) != _stamp(os.fstat(fd)):
        raise ValueError(_CHANGED)
    return _stamp(info)


def _binding(parent, name, category, media):
    """Bind the displayed values to the actual open files, including the marker."""
    if category == "archive":
        media.recheck()
        return _entry(parent, name, media.fd), media.info
    directory = media.directory
    snapshot = category == "snapshot"
    marker = _SNAPSHOT if snapshot else _MARKER
    before = os.stat(marker, dir_fd=directory, follow_symlinks=False)
    details = descriptor(directory, snapshot=snapshot)
    after = os.stat(marker, dir_fd=directory, follow_symlinks=False)
    expected = (Descriptor(media.kind, media.size, media.digest, media.variables_size, media.variables_digest)
                if snapshot else Descriptor(media.kind, media.size))
    if _stamp(before) != _stamp(after) or details != expected:
        raise ValueError(_CHANGED)
    disk = _entry(directory, _DISKS[media.kind], media.fd)
    return _entry(parent, name, directory), _stamp(after), disk, details, media.variables


class Library:
    def __init__(self, parent):
        self._parent = parent
        self._path = folder_path(parent)
        self._bindings = {}

    def _check_folder(self):
        if self._parent is None:
            raise ValueError("The library is closed.")
        with _directory(self._path) as current:
            if not os.path.samestat(os.fstat(current), os.fstat(self._parent)):
                raise ValueError("The library folder changed. Reopen it.")

    @property
    def available_bytes(self):
        self._check_folder()
        fs = os.fstatvfs(self._parent)
        return max(0, fs.f_bavail) * fs.f_frsize

    def scan(self):
        """Probe with the normal media locks. Release every lock before returning."""
        self._bindings.clear()
        self._check_folder()
        items = []
        with os.scandir(self._parent) as entries:
            for entry in entries:
                category = _category(entry.name)
                if category is not None:
                    if len(items) >= _MAX_ROWS:
                        raise ValueError("Choose a library with at most 256 machines, snapshots and archives.")
                    items.append((entry.name, category))
        rows = []
        bindings = {}
        # Match the displayed names. The machine "Lab" belongs before "Lab backup".
        for name, category in sorted(items, key=lambda item: (Path(item[0]).stem.casefold(), item[0])):
            try:
                with _OPENERS[category](self._path / name) as media:
                    binding = _binding(self._parent, name, category, media)
                    row = Row(name, category, media.kind, media.size, "ready")
            except (ValueError, OSError) as exc:
                # Machine locks wrap a nonblocking flock failure in ValueError.
                busy = isinstance(exc, BlockingIOError) or isinstance(exc.__context__, BlockingIOError)
                row = Row(name, category, "", 0, "busy" if busy else "unavailable")
            else:
                bindings[row] = binding
            rows.append(row)
        self._check_folder()
        self._bindings = bindings
        return tuple(rows)

    @contextmanager
    def open(self, row):
        """Hand setup the same locked media that passed the comparison."""
        self._check_folder()
        if type(row) is not Row or row not in self._bindings:
            raise ValueError("Choose an available item from the current library.")
        with _OPENERS[row.category](self._path / row.name) as media:
            if self._bindings[row] != _binding(self._parent, row.name, row.category, media):
                raise ValueError(_CHANGED)
            self._check_folder()
            yield media


@contextmanager
def open_library(path):
    with _directory(Path(path)) as parent:
        library = Library(parent)
        try:
            yield library
        finally:
            library._parent = None
            library._bindings.clear()
