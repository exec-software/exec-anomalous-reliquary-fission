# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""One reviewed installation in a private, operator-owned Dimension inventory."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from bundle import _DIRECTORY, _directory, _file, _private, _publish, folder_path


PACKAGE = "org.anomalous.fission"
COMMANDS = {
    f"create.{PACKAGE}": "Fission profile",
    f"preset.{PACKAGE}": "Guest overview",
    f"place.{PACKAGE}.status": "Guest status",
    f"place.{PACKAGE}.lifecycle": "Guest lifecycle",
}
HOST_FILES = ("admission.py", "archives.py", "bundle.py", "catalogue.py", "chooser.py", "clipboard.py",
              "android.py", "android_device.py", "desk.py", "history.py", "hub.py", "hub_window.py",
              "launcher.py", "library.py", "local_model.py", "machine.py", "media.py", "monitor.py", "provider.py",
              "resources.py", "screen_stream.py", "startup.py", "storage.py", "toolchain.py", "fission.nildata")
RUNTIME_FILES = ("approval.native", "catalogue.native", "desk.native", "linux-nested.so",
                 "planner.native", "preferences.native")
_EXECUTABLES = {"Fission", "lib/fission/fission", *(f"lib/fission/runtime/{name}" for name in RUNTIME_FILES)}
_FILES = {
    *_EXECUTABLES, "bin/fission", *(f"lib/fission/code/{name}" for name in HOST_FILES),
    f"share/applications/{PACKAGE}.desktop", f"share/icons/hicolor/scalable/apps/{PACKAGE}.svg",
    *(f"share/doc/fission/{name}" for name in ("readme.md", "notice.md", "version")),
    *(f"share/licenses/fission/{name}" for name in ("Fission", "NIL", "Dimension", "Lambda", "Display", "Runtime")),
}
_HEX = r"[0-9a-f]{64}"
LINK = "../lib/fission/fission"


def _read_file(parent, name, relative, digest):
    """Measure one pinned regular file and retain the exact declaration bytes."""
    ref = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
    try:
        before = os.fstat(ref)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or
                bool(before.st_mode & 0o111) != (relative in _EXECUTABLES)):
            raise ValueError(f"Invalid packaged file or execution mode at {relative}.")
        raw = open(f"/proc/self/fd/{ref}", "rb")
    finally:
        os.close(ref)
    with raw:
        digest.update(b"x" if relative in _EXECUTABLES else b"f")
        digest.update(before.st_size.to_bytes(8, "big"))
        declaration = None
        if relative == "lib/fission/code/fission.nildata":
            declaration = raw.read(65537)
            if not 0 < len(declaration) <= 65536 or b"\x00" in declaration:
                raise ValueError("Invalid Fission declaration.")
            digest.update(declaration)
        else:
            for chunk in iter(lambda: raw.read(1024 ** 2), b""):
                digest.update(chunk)
        if before.st_ctime_ns != os.fstat(raw.fileno()).st_ctime_ns or raw.tell() != before.st_size:
            raise ValueError("The package changed during measurement.")
        return declaration


def measure(prefix):
    """Frame a complete, ordered tree by relative name, type, length and bytes."""
    digest = hashlib.sha256(b"fission.prefix.v1\0")
    declaration = None

    def visit(parent, directory):
        nonlocal declaration
        names = {path[len(directory):].split("/", 1)[0] for path in _FILES if path.startswith(directory)}
        if set(os.listdir(parent)) != names:
            raise ValueError(f"Unexpected or missing files in the Fission package at {directory or '.'}.")
        for name in sorted(names):
            relative = directory + name
            digest.update(relative.encode("ascii") + b"\0")
            if relative == "bin/fission":
                if os.readlink(name, dir_fd=parent) != LINK:
                    raise ValueError("Unexpected Fission launcher link.")
                digest.update(b"l" + LINK.encode("ascii") + b"\0")
            elif relative in _FILES:
                source = _read_file(parent, name, relative, digest)
                if source is not None:
                    declaration = source
            else:
                digest.update(b"d")
                child = os.open(name, _DIRECTORY | os.O_RDONLY, dir_fd=parent)
                try:
                    visit(child, relative + "/")
                finally:
                    os.close(child)

    with _directory(prefix) as root:
        visit(root, "")
    return digest.hexdigest(), declaration


@dataclass(frozen=True)
class Selection:
    revision: int
    digest: str
    artifact_sha256: str | None
    divider: int
    commands: tuple[str, ...]

    def describe(self, operation):
        if operation == "plan":
            verb = "Register" if self.artifact_sha256 else "Withdraw"
            print(f"{verb} Fission v1-rc.1 at catalogue revision {self.revision}")
        else:
            print(f"Fission catalogue revision {self.revision}")
        if self.artifact_sha256:
            print("Package SHA-256  " + self.artifact_sha256)
        else:
            print("No registered cards.")
        print(("Review digest    " if operation == "plan" else "Snapshot digest  ") + self.digest)
        if operation == "list" and self.artifact_sha256 and not self.commands:
            print("No matching commands.")
        for command in self.commands:
            print(f"{COMMANDS[command]:<19}  {command}")


def _reply(data, op, measured, approved, query):
    try:
        line, *commands = data.decode("ascii").removesuffix("\n").split("\n")
    except UnicodeError:
        raise RuntimeError("Invalid catalogue response.") from None
    match = re.fullmatch(rf"ok (0|[1-9][0-9]{{0,18}}) ({_HEX}) (-|{_HEX}) (0|500)", line)
    if not data.endswith(b"\n") or not match or int(match[1]) >= 2 ** 63:
        raise RuntimeError("Invalid catalogue response.")
    revision, digest, artifact, edge = match.groups()
    installed = artifact != "-"
    placed = op == "list" and installed
    if (installed and (artifact != measured or revision == "0")
            or (op in ("plan", "apply") and not installed)
            or (op in ("init", "plan-withdraw", "withdraw") and installed)
            or (op == "init" and revision != "0")
            or (op in ("apply", "withdraw") and digest != approved)
            or (int(edge) == 500) != placed or (commands and not placed)
            or len(commands) != len(set(commands)) or any(key not in COMMANDS for key in commands)
            or (placed and not query and commands != list(COMMANDS))):
        raise RuntimeError("The catalogue did not confirm the requested edition or placement.")
    return Selection(int(revision), digest, artifact if installed else None, int(edge), tuple(commands))


def _check_store(folder):
    _private(folder, directory=True)
    for name in ("inventory.lock", "inventory.bin"):
        with _file(folder, name, os.O_RDONLY):
            pass


def _run(prefix, folder, op, approved, query):
    if op != "init":
        _check_store(folder)
    measured, source = measure(prefix)
    with tempfile.TemporaryDirectory(prefix="fission-catalogue-") as tmp:
        declaration = Path(tmp) / "fission.nildata"
        declaration.write_bytes(source)
        command = [prefix / "lib/fission/runtime/catalogue.native", op, f"/proc/self/fd/{folder}/.",
                   declaration, measured, approved, query]
        result = subprocess.run(command, cwd=tmp, stdin=subprocess.DEVNULL, capture_output=True,
                                pass_fds=(folder,), timeout=30)
    if result.returncode:
        reason = result.stderr.decode("ascii", errors="replace").strip()
        if not re.fullmatch(r"[ -~]{1,200}", reason):
            reason = "The catalogue worker could not complete this operation."
        raise ValueError(reason)
    _check_store(folder)
    return _reply(result.stdout, op, measured, approved, query)


def catalogue(prefix, store, operation, *, approve="-", withdraw=False, search=""):
    if operation in ("apply", "plan") and withdraw:
        operation = "withdraw" if operation == "apply" else "plan-withdraw"
    if operation in ("apply", "withdraw") and not re.fullmatch(_HEX, approve):
        raise ValueError("Review the proposed change and supply its full lowercase SHA-256 digest.")
    if not re.fullmatch(r"[ -~]{0,96}", search):
        raise ValueError("Use a search term of up to 96 printable ASCII characters.")
    if operation != "init":
        with _directory(store) as folder:
            return _run(prefix, folder, operation, approve, search)

    # Publish the two initial files together. Never create an empty
    # inventory in place of a damaged store or an existing directory.
    if store.name in ("", ".", "..") or store.name.endswith((".fission", ".fission-snapshot")):
        raise ValueError("Choose a new folder for the private catalogue.")
    with _directory(store.parent) as parent:
        if folder_path(parent).is_relative_to(prefix):
            raise ValueError("Keep the catalogue outside the package.")
        with tempfile.TemporaryDirectory(dir=f"/proc/self/fd/{parent}", prefix=".cards-") as tmp:
            name = Path(tmp).name
            folder = os.open(name, _DIRECTORY | os.O_RDONLY, dir_fd=parent)
            try:
                result = _run(prefix, folder, operation, approve, search)
                os.fsync(folder)
                _publish(parent, name, store.name)
                os.fsync(parent)
                return result
            finally:
                os.close(folder)


def _identity(fd):
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


def _reference(folder):
    """Compare the reviewed objects without interpreting Dimension's private format."""
    _private(folder, directory=True)
    with _file(folder, "inventory.lock", os.O_RDONLY) as lock, _file(folder, "inventory.bin", os.O_RDONLY) as data:
        before = os.fstat(data)
        raw = os.pread(data, 32769, 0)
        if (not 0 < len(raw) <= 32768 or len(raw) != before.st_size
                or before.st_ctime_ns != os.fstat(data).st_ctime_ns):
            raise ValueError("The catalogue snapshot is incomplete or changing.")
        return _identity(folder), _identity(lock), _identity(data), before.st_ctime_ns, raw


@dataclass(frozen=True)
class Registration:
    """One reviewed edition. The SDK owns the inventory format and admission rules."""

    prefix: Path
    store: Path
    edition: Selection
    reference: tuple

    def current(self, *, full=True):
        try:
            if full and measure(self.prefix)[0] != self.edition.artifact_sha256:
                return False
            with _directory(self.store) as folder:
                return _reference(folder) == self.reference
        except (ValueError, OSError):
            return False

    def recheck(self):
        if not self.current(full=False) or catalogue(self.prefix, self.store, "list") != self.edition:
            raise ValueError("The registered overview changed. Reopen the catalogue.")

    @contextmanager
    def admission(self, command):
        # Only the short-lived worker inherits the pinned directory, never
        # the model, the window, the planner or the virtual machine.
        with _directory(self.store) as folder:
            if _reference(folder) != self.reference:
                raise ValueError("The reviewed catalogue changed.")
            selection = self.edition
            yield [*command, f"/proc/self/fd/{folder}/.", str(selection.revision),
                   selection.digest, selection.artifact_sha256], (folder,)

    @contextmanager
    def dispatch_lock(self):
        # Acquire after the worker has exited and the transition has been
        # planned. The guard must remeasure under this lock before using QMP.
        with _directory(self.store) as folder, _file(folder, "inventory.lock", os.O_RDONLY) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if _identity(lock) != self.reference[1]:
                raise ValueError("The reviewed inventory lock changed.")
            yield


def opening(prefix, store):
    """Bracket the SDK's verified listing with observations of the same snapshot."""
    with _directory(store) as folder:
        reference = _reference(folder)
    selected = catalogue(prefix, store, "list")
    if not selected.commands:
        raise ValueError("The catalogue is empty. Plan and apply a Fission registration first.")
    registration = Registration(prefix, store, selected, reference)
    if not registration.current(full=False):
        raise ValueError("The registered overview changed. Reopen the catalogue.")
    return registration
