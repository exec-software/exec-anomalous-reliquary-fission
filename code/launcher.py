# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""One optional, per-user Linux menu entry for a reviewed Fission overview."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from bundle import _directory, _file, _publish, folder_path
from catalogue import PACKAGE, opening


ENTRY = f"{PACKAGE}.cards.desktop"
_MAX_ENTRY = 65536


def _binding(registration):
    # The snapshot digest identifies the reviewed content. Also distinguish a
    # newly initialized inventory that happens to contain the same edition.
    edition = registration.edition
    folder, lock, snapshot, modified, _ = registration.reference
    fields = ["fission.launcher.v1", str(registration.prefix), str(registration.store),
              edition.revision, edition.digest, edition.artifact_sha256, folder, lock, snapshot, modified]
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode("ascii")).hexdigest()


def _argument(path):
    # Desktop files decode string escapes first, then Exec quoting. A literal
    # percent sign must survive field-code expansion as well.
    value = re.sub(r'(["$`\\])', r'\\\1', str(path))
    return '"' + value.replace("\\", "\\\\").replace("%", "%%") + '"'


def _entry(prefix, store, binding):
    if not all(str(path).isprintable() and path.is_absolute() for path in (prefix, store)):
        raise ValueError("Use printable absolute paths for the Fission build and catalogue.")
    # GIO looks up the executable before expanding %% in the command line.
    if any(c in str(prefix) for c in "%="):
        raise ValueError("To pin Fission, move its build to a path without % or = characters.")
    executable = _argument(prefix / "bin/fission")
    icon = str(prefix / f"share/icons/hicolor/scalable/apps/{PACKAGE}.svg").replace("\\", "\\\\")
    return (f"[Desktop Entry]\nType=Application\nName=Fission Guest Overview\n"
            "GenericName=Virtual Machine Host\nComment=Review Fission guest controls and choose a machine\n"
            f"Exec={executable} cards launch {_argument(store)} --binding {binding}\n"
            f"Icon={icon}\nTerminal=false\nCategories=System;Emulator;\n"
            "Keywords=Anomalous;virtual machine;VM;QEMU;KVM;ISO;\n"
            f"X-Fission-Registration={binding}\n").encode("utf-8")


def _menu(prefix, store):
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not home.is_absolute() or ".." in home.parts or home.anchor != "/":
        raise ValueError("Set XDG_DATA_HOME to an absolute directory without parent references.")
    path = home / "applications"
    if (path.is_relative_to(prefix) or path.is_relative_to(store)
            or any(part.endswith((".fission", ".fission-snapshot")) for part in path.parts)):
        raise ValueError("Keep the applications directory outside Fission packages, catalogues and disks.")
    return path


def _read(parent, prefix, store):
    try:
        with _file(parent, ENTRY, os.O_RDONLY) as fd:
            info = os.fstat(fd)
            raw = os.pread(fd, _MAX_ENTRY + 1, 0)
            changed = info.st_ctime_ns != os.fstat(fd).st_ctime_ns
    except ValueError as exc:
        raise ValueError("The existing menu entry is not a private Fission shortcut. It was left unchanged.") from exc
    if changed or not 0 < len(raw) == info.st_size <= _MAX_ENTRY:
        raise ValueError("The overview shortcut is incomplete or changing.")
    match = re.search(rb"\nX-Fission-Registration=([a-f0-9]{64})\n\Z", raw)
    if not match or raw != _entry(prefix, store, match[1].decode("ascii")):
        raise ValueError("This menu entry was edited or belongs to a different build or catalogue.")
    return info, match[1].decode("ascii")


def _publish_entry(parent, contents):
    # Stage alongside the target under an undiscoverable name. Even an
    # unrelated application racing this publication cannot be overwritten.
    with tempfile.NamedTemporaryFile(dir=f"/proc/self/fd/{parent}", prefix=".fission-", delete=False) as staged:
        name = Path(staged.name).name
        try:
            staged.write(contents)
            staged.flush()
            os.fsync(staged.fileno())
            _publish(parent, name, ENTRY)
        except BaseException:
            os.unlink(name, dir_fd=parent)
            raise


def shortcut(prefix, store, *, remove=False):
    # Normalize parent references only after checking every component.
    # A lexical collapse of link/.. can select a different catalogue.
    store = store.absolute()
    if ".." in store.parts:
        with _directory(store) as folder:
            store = folder_path(folder)
    menu = _menu(prefix, store)
    if not remove:
        registration = opening(prefix, store)
        binding = _binding(registration)
        contents = _entry(prefix, store, binding)
    with _directory(menu, create=not remove) as parent:
        info = os.fstat(parent)
        if info.st_uid != os.geteuid() or info.st_mode & stat.S_IWOTH:
            raise ValueError("Use your own applications directory without public write access.")
        fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if remove:
            # Unpin still works after withdrawal. Never recreate the store.
            before, _ = _read(parent, prefix, store)
            now = os.stat(ENTRY, dir_fd=parent, follow_symlinks=False)
            if not os.path.samestat(before, now) or before.st_ctime_ns != now.st_ctime_ns:
                raise ValueError("The overview shortcut changed before removal.")
            os.unlink(ENTRY, dir_fd=parent)
        else:
            with registration.dispatch_lock():
                if not registration.current():
                    raise ValueError("The catalogue changed before pinning. Review it again.")
                try:
                    _publish_entry(parent, contents)
                except FileExistsError:
                    if _read(parent, prefix, store)[1] != binding:
                        raise ValueError("Unpin the previous overview before pinning this registration.") from None
        os.fsync(parent)
    return menu / ENTRY


def pinned(prefix, store, binding):
    """Resolve the desktop request only to the exact currently pinned overview."""
    if not re.fullmatch("[a-f0-9]{64}", binding) or not store.is_absolute():
        raise ValueError("Invalid Fission overview shortcut.")
    menu = _menu(prefix, store)
    with _directory(menu) as parent:
        before, expected = _read(parent, prefix, store)
    if expected != binding:
        raise ValueError("The overview shortcut changed. Reopen the applications menu.")
    registration = opening(prefix, store)
    if _binding(registration) != binding:
        raise ValueError("The pinned Fission registration changed.")
    # The native catalogue worker runs in a separate process. An unpin or
    # replacement during its round trip must cancel this activation.
    with _directory(menu) as parent:
        after, current = _read(parent, prefix, store)
    if (current != binding or not os.path.samestat(before, after)
            or before.st_ctime_ns != after.st_ctime_ns):
        raise ValueError("The overview shortcut changed during launch.")
    return registration
