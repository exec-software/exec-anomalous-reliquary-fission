# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private cross-folder references. The index never contains launch commands."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat

from bundle import _directory, _file, _private
from machine import capacity_bytes, open_machine
from media import open_media

PLATFORMS = {"linux": "Linux", "anomalous": "Anomalous", "windows": "Windows",
             "android": "Android", "macos": "macOS", "ios": "iOS"}
APPLE = {"macos", "ios"}
LIMIT = 128
_INDEX = "images.json"
_MAX_BYTES = 1024 * 1024
_CHANGED = "The selected image changed. Refresh the hub before opening it."


def default_store():
    root = Path(os.environ.get("XDG_STATE_HOME", ""))
    return (root if root.is_absolute() else Path.home() / ".local/state") / "fission/hub"


@dataclass(frozen=True)
class Entry:
    name: str
    platform: str
    path: str
    device: int
    inode: int

    def __post_init__(self):
        if (type(self.name) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()+-]{0,39}", self.name)
                or self.name != self.name.strip()):
            raise ValueError("Use a name of 1 to 40 characters starting with a letter or number.")
        if (type(self.platform) is not str or self.platform not in PLATFORMS
                or type(self.path) is not str or not self.path.startswith("/") or self.path.startswith("//")
                or ".." in Path(self.path).parts or any(c in self.path for c in "\n\r\0")
                or any(type(n) is not int or n < 0 for n in (self.device, self.inode))):
            raise ValueError("Invalid hub reference.")


@dataclass(frozen=True)
class Item:
    name: str
    platform: str
    state: str
    kind: str = ""
    size: int = 0
    modes: tuple[str, ...] = ()
    entry: Entry | None = None
    stamp: tuple = ()

    def inventory(self):
        return dict(name=self.name, platform=self.platform, state=self.state, kind=self.kind,
                    bytes=self.size, boot_modes=self.modes, provider=self.provider)

    @property
    def provider(self):
        if self.platform in APPLE:
            return "mac-required"
        return "android-emulator" if self.entry is None else "qemu-x86_64"


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate hub field.")
    return result


def _read(directory):
    try:
        with _file(directory, _INDEX, os.O_RDONLY) as fd:
            raw = os.read(fd, _MAX_BYTES + 1)
    except FileNotFoundError:
        return []
    if len(raw) > _MAX_BYTES:
        raise ValueError("Hub index is too large.")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if (type(data) is not dict or set(data) != {"version", "images"} or type(data["version"]) is not int
                or data["version"] != 1 or type(data["images"]) is not list or len(data["images"]) > LIMIT):
            raise ValueError("Unsupported hub index.")
        entries = [Entry(**entry) for entry in data["images"]]
    except (TypeError, RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid hub index.") from exc
    if len({e.name.casefold() for e in entries}) != len(entries):
        raise ValueError("Duplicate names in the hub.")
    return entries


def _write(directory, entries):
    payload = json.dumps(dict(version=1, images=[asdict(e) for e in entries]), sort_keys=True).encode() + b"\n"
    if len(payload) > _MAX_BYTES:
        raise ValueError("Hub index is too large.")
    name = ".hub-" + secrets.token_hex(12)
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, _INDEX, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(name, dir_fd=directory)
        except FileNotFoundError:
            pass


@contextmanager
def _locked(store, *, write=False):
    if any(part.endswith((".fission", ".fission-snapshot")) for part in Path(store).absolute().parts):
        raise ValueError("Keep the development hub outside machines and snapshots.")
    with _directory(Path(store), create=write) as fd:
        _private(fd, directory=True)
        try:
            fcntl.flock(fd, fcntl.LOCK_NB | (fcntl.LOCK_EX if write else fcntl.LOCK_SH))
        except BlockingIOError:
            raise ValueError("The development hub is busy. Try again.") from None
        rows = _read(fd)
        yield rows
        if write:
            _write(fd, rows)


def entries(store):
    try:
        with _locked(store) as rows:
            return tuple(rows)
    except FileNotFoundError:
        return ()


def _identity(path):
    with _directory(path.parent) as parent:
        info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) and not (path.suffix == ".fission" and stat.S_ISDIR(info.st_mode)):
        raise ValueError("Choose a local file or a saved machine, without symbolic links.")
    return info.st_dev, info.st_ino


@contextmanager
def _source(entry):
    path = Path(entry.path)
    if path.suffix == ".fission":
        with open_machine(path) as media:
            info = os.fstat(media.directory)
            if (info.st_dev, info.st_ino) != (entry.device, entry.inode):
                raise ValueError(_CHANGED)
            yield media
    else:
        if path.parent.suffix in (".fission", ".fission-snapshot"):
            raise ValueError("Choose the machine marker or restore the snapshot before adding it.")
        with _directory(path.parent) as parent, open_media(f"/proc/self/fd/{parent}/{path.name}") as media:
            info = os.fstat(media.fd)
            if (info.st_dev, info.st_ino) != (entry.device, entry.inode):
                raise ValueError(_CHANGED)
            yield media


def _describe(entry, media):
    info = os.fstat(media.fd)
    stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
             getattr(media, "variables", None))
    size = media.size if media.persistent or media.kind == "iso" else capacity_bytes(media)
    return Item(entry.name, entry.platform, "review", "machine" if media.persistent else media.kind,
                size, media.boot_modes, entry, stamp)


def inspect(entry):
    def unavailable(state):
        return Item(entry.name, entry.platform, state, entry=entry)

    try:
        path = Path(entry.path)
        if _identity(path) != (entry.device, entry.inode):
            return unavailable("replaced")
        if entry.platform in APPLE:
            return Item(entry.name, entry.platform, "mac-required", "reference", entry=entry)
        with _source(entry) as media:
            return _describe(entry, media)
    except FileNotFoundError:
        return unavailable("missing")
    except (ValueError, OSError) as exc:
        if isinstance(exc, BlockingIOError) or isinstance(exc.__context__, BlockingIOError):
            return unavailable("busy")
        return unavailable("unavailable")


def add(store, platform, path, name):
    path = Path(path).absolute()
    if path.name == "machine.fission" and path.parent.suffix == ".fission":
        _identity(path)
        path = path.parent
    entry = Entry(name, platform, str(path), *_identity(path))
    if platform not in APPLE:
        with _source(entry) as media:
            _describe(entry, media)
    with _locked(store, write=True) as rows:
        if len(rows) >= LIMIT:
            raise ValueError("The hub already has 128 references.")
        if any(row.name.casefold() == name.casefold() for row in rows):
            raise ValueError("Choose a name that is not already in the hub.")
        if any((row.device, row.inode) == (entry.device, entry.inode) for row in rows):
            raise ValueError("This source is already in the hub.")
        rows.append(entry)
    return entry


def forget(store, entry):
    with _locked(store, write=True) as rows:
        if entry not in rows:
            raise ValueError(_CHANGED)
        rows.remove(entry)


def scan(store, sdk_images=()):
    items = [inspect(entry) for entry in entries(store)]
    items.extend(Item(image, "android", "emulator", "sdk") for image in sdk_images)
    return tuple(sorted(items, key=lambda row: (tuple(PLATFORMS).index(row.platform), row.name.casefold())))


def recheck(store, item, media):
    entry = item.entry
    if (entry not in entries(store) or _identity(Path(entry.path)) != (entry.device, entry.inode)
            or _describe(entry, media) != item):
        raise ValueError(_CHANGED)


@contextmanager
def open_item(store, item):
    entry = item.entry
    if entry is None or entry.platform in APPLE or item.state != "review" or entry not in entries(store):
        raise ValueError("Select a current, available PC image for setup.")
    with _source(entry) as media:
        recheck(store, item, media)
        yield media
