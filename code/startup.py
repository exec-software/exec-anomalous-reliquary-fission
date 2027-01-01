# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Operator-only, pre-boot review. The picker and display never receive a guest."""

from collections import Counter
import os
from pathlib import Path
import re
import subprocess
from typing import NamedTuple

from admission import build_admission
from archives import ArchiveSelection
from bundle import folder_path
from chooser import confirm_library_item
from machine import Snapshot, default_firmware
from provider import Refused
from storage import StorageError, enclosing_folder, folder_usage
from toolchain import sdk_path


def desktop_commands(root, sdk, scratch, runtime):
    if runtime is None:
        worker = build_admission(root, sdk, scratch)
    else:
        worker = [runtime / "approval.native", root / "code/fission.nildata"]
        if not worker[0].is_file() or not os.access(worker[0], os.X_OK):
            raise Refused("Incomplete Fission installation. Check approval.native.")
    return display_command(root, scratch, runtime, sdk=sdk), worker


def display_command(root, scratch, runtime, *, sdk=None):
    declaration = root / "code/fission.nildata"
    if runtime is None:
        bundle = scratch / "display"
        # A standalone history window has no planner to select the SDK.
        # An active desk keeps the generation selected before building.
        selected = sdk if sdk is not None else sdk_path(root)
        env = os.environ.copy()
        if selected is not None:
            env["NIL_SDK"] = str(selected)
        subprocess.run(["bash", root / "code/desk-build.sh", bundle, "--launch"],
                       env=env, check=True, timeout=120, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        binary = bundle / "desk.native"
        command = [binary] if binary.is_file() else [bundle / "desk", "--memory-mode=safe", "--"]
    else:
        bundle = runtime
        command = [bundle / "desk.native"]
        for path in (command[0], bundle / "linux-nested.so", declaration):
            access = os.X_OK if path == command[0] else os.R_OK
            if not path.is_file() or not os.access(path, access):
                raise Refused(f"Incomplete Fission installation. Check {path.name}.")
    return command + [bundle / "linux-nested.so", declaration]


def image_label(image):
    # Render only a short literal label. Keep delimiters, line breaks and
    # directional controls out of the Ny snapshot and the host's UI.
    name = re.sub(r"[^ -~]|[|]", "?", Path(image).name)
    return name if len(name) <= 42 else name[:23] + "..." + name[-16:]


class Choice(NamedTuple):
    action: str
    memory: str
    cores: str
    engine: str
    console: int  # 0 desk preview, 1 separate window, 2 local stream
    dark: bool
    storage: str = "temporary"
    capacity: str = "8"
    remember: bool = False
    firmware: str = "bios"
    disk_format: str | None = None
    relative: bool = False
    gpu: bool = False
    clipboard: bool = False


def parse_setup(reply, *, boot_modes=None, iso_source=False):
    if reply == b"cancel\n":
        return None
    match = re.fullmatch(rb"(start|choose|cdrom|snapshot|archive|check|restore|save|reset|usage) ([1-9][0-9]{1,4}) "
                         rb"([1-8]) (kvm|tcg) ([012]) ([01]) (temporary|create|saved|snapshot|archive) "
                         rb"(1|2|4|8|16|32|64|128|256)( remember)?(?: (bios|uefi)(?: (qcow2))?)?"
                         rb"(?: linux-([01])([01])([01]))?\n",
                         reply)
    if (not match or not 64 <= int(match[2]) <= 16384
            or (match[9] and match[7] != b"create")):
        raise Refused("The setup window did not confirm a valid machine.")
    action, memory, cores, engine, console, dark, storage, capacity = (v.decode("ascii") for v in match.groups()[:8])
    # Recovery and legacy setup have no firmware field. A current boot
    # review must name an offered mode explicitly, even when only one fits.
    firmware = match[10].decode("ascii") if match[10] else None
    if (boot_modes is None and firmware is not None) or (boot_modes is not None and firmware not in boot_modes):
        raise Refused("The firmware response does not match the selected image.")
    if match[11] and (not iso_source or storage != "create" or action not in ("start", "choose")):
        raise Refused("Choose a new installation disk before selecting its format.")
    if match[12] and (console != "1" or firmware is None or storage in ("snapshot", "archive")):
        raise Refused("Console options require a separate guest window.")
    return Choice(action, memory, cores, engine, int(console), dark == "1", storage, capacity,
                  bool(match[9]), firmware or "bios", "qcow2" if match[11] else None,
                  match[12] == b"1", match[13] == b"1", match[14] == b"1")


def _amount(size):
    if size >= 1024 ** 4:
        return f"{size / 1024 ** 4:.1f} TiB"
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f} GiB"
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.1f} MiB"
    return f"{size / 1024:.1f} KiB"


def _settings(image, media, plan, kvm, assistant, previous, *, cdrom=None, notice="", initial_dark=False):
    label = Path(image)
    snapshot = isinstance(media, Snapshot)
    archive = isinstance(media, ArchiveSelection)
    if snapshot or archive:
        storage = "archive" if archive else "snapshot"
        digest = media.digest
    else:
        storage = "saved" if getattr(media, "persistent", False) else "temporary"
        digest = ""
    if ((storage == "saved" and label.name == "machine.fission" and label.parent.suffix == ".fission")
            or (snapshot and label.name == "snapshot.fission" and label.parent.suffix == ".fission-snapshot")):
        label = label.parent
    # A dismissed picker retains the edits returned by the previous
    # window. Its original "saved" notice may no longer describe them.
    if (storage == "saved" and previous and notice not in ("Snapshot saved.", "Archive saved and verified.")
            and not notice.startswith("Folder limit")):
        baseline = (str(plan["memory_mib"]), str(plan["cpus"]), plan["accelerator"])
        if (previous.memory, previous.cores, previous.engine) != baseline:
            notice = "Changes apply once unless you save defaults."
    fields = (plan["profile"], previous.memory if previous else plan["memory_mib"],
              previous.cores if previous else plan["cpus"], previous.engine if previous else plan["accelerator"],
              image_label(label), _amount(media.size), int(kvm), int(assistant),
              int(previous.console if previous else True), int(previous.dark if previous else initial_dark),
              previous.storage if previous else storage, previous.capacity if previous else "8",
              image_label(cdrom) if cdrom is not None else "-", notice or "-",
              digest[:32] or "-", digest[32:] or "-", int(bool(previous and previous.remember)))
    if archive:
        fields += (_amount(media.archive_bytes),)
    return storage, fields


def _display(command, scratch, fields, mode="setup"):
    path = scratch / mode
    path.write_text("|".join(map(str, fields)), encoding="ascii")
    try:
        # The setup window has no request pipe, model or inherited media.
        # No user decision has a timeout. Accept exactly one clean final reply.
        display = subprocess.run([*command, path, "--" + mode], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, env=dict(os.environ, SDL_APP_NAME="Fission"))
        if display.returncode:
            label = {"catalogue": "the catalogue", "library": "the machine library",
                     "hub": "the development hub"}.get(mode, "the machine settings")
            raise Refused(f"Fission could not open {label}.")
        return display.stdout
    finally:
        path.unlink(missing_ok=True)


def review_catalogue(command, scratch, selection, *, browse=False):
    """Show the placement and permitted choices without giving the display a path."""
    fields = (selection.revision, selection.artifact_sha256, selection.divider,
              *(name.removeprefix("place.") for name in selection.commands if name.startswith("place.")))
    if browse:
        fields += ("browse",)
    reply = _display(command, scratch, fields, "catalogue")
    if reply == b"cancel\n":
        return None
    if reply == b"open\n":
        return "open"
    if browse and reply == b"library\n":
        return "library"
    raise Refused("The catalogue did not confirm a valid selection.")


class LibraryView(NamedTuple):
    category: str = "all"
    page: int = 1
    dark: bool = False
    query: str = ""


def _library_rows(rows, labels, view):
    query = view.query.lower()
    category = "iso" if view.category == "attach" else view.category
    return [row for row, label in zip(rows, labels)
            if (category == "all" or row.category == category) and query in label.lower()]


def _library_labels(rows):
    """Disambiguate even across pages and reserve the literal names already present."""
    labels = [image_label(Path(row.name).stem).strip() or "(unnamed)" for row in rows]
    counts = Counter((row.category, label.casefold()) for row, label in zip(rows, labels))
    aliases = {}
    for index, (row, label) in enumerate(zip(rows, labels)):
        if counts[row.category, label.casefold()] < 2:
            continue
        number = 1
        while True:
            suffix = f" [{number}]"
            candidate = label[:42 - len(suffix)] + suffix
            key = (row.category, candidate.casefold())
            if key not in counts:
                counts[key] = 1
                aliases[row] = labels[index] = candidate
                break
            number += 1
    return labels, aliases


def review_library(command, scratch, directory, rows, available, view):
    """Translate one visible slot into the host's original, still-bound row."""
    attaching = view.category == "attach"
    if attaching and any(row.category != "iso" for row in rows):
        raise Refused("Only discs can appear in the attachment picker.")
    # Use one set of display names for every filter and for the final slot.
    labels, aliases = _library_labels(rows)
    count = len(_library_rows(rows, labels, view))
    page = min(view.page, max(1, (count + 5) // 6))
    folder = image_label(Path(directory).absolute()) or "/"
    suffix = f"|{view.query}" if view.query else ""
    lines = [f"{folder}|{_amount(available)}|{view.category}|{page}|{int(view.dark)}{suffix}"]
    for row, label in zip(rows, labels):
        size = _amount(row.capacity) if row.capacity else "-"
        kind = row.kind or "-"
        if row.boot_modes:
            kind = "both" if len(row.boot_modes) == 2 else row.boot_modes[0]
        lines.append(f"{row.category}|{label}|{kind}|{size}|{row.state}")
    reply = _display(command, scratch, ("\n".join(lines),), "library")
    if reply == b"cancel\n":
        return None
    match = re.fullmatch(rb"(refresh|choose|review [1-6]) (all|machine|snapshot|archive|iso|attach) "
                         rb"([1-9][0-9]?) ([01])(?:\|([\x20-\x7b\x7d-\x7e]{1,32}))?\n", reply)
    if not match or (match[2] == b"attach") != attaching:
        raise Refused("The library did not confirm a valid selection.")
    action = match[1].decode("ascii")
    view = LibraryView(match[2].decode("ascii"), int(match[3]), match[4] == b"1",
                       (match[5] or b"").decode("ascii"))
    visible = _library_rows(rows, labels, view)
    if view.page > max(1, (len(visible) + 5) // 6):
        raise Refused("The selected library page is unavailable.")
    if action in ("refresh", "choose"):
        return view, action, None
    offset = (view.page - 1) * 6 + int(action[-1]) - 1
    if offset >= len(visible) or visible[offset].state != "ready":
        raise Refused("The selected library item is unavailable.")
    row = visible[offset]
    if row in aliases and not confirm_library_item(aliases[row], row.name):
        return view, "refresh", None
    return view, "review", row


def review_machine(command, scratch, image, media, plan, kvm, assistant, previous=None, *, cdrom=None, notice="",
                   initial_dark=False, boot_modes=None):
    storage, fields = _settings(image, media, plan, kvm, assistant, previous, cdrom=cdrom, notice=notice,
                                initial_dark=initial_dark)
    if storage in ("saved", "temporary"):
        if boot_modes is None:
            boot_modes = getattr(media, "boot_modes", None)
        if boot_modes is not None:
            if boot_modes not in (("bios",), ("uefi",), ("bios", "uefi")):
                raise Refused("The selected image has no supported firmware choices.")
            # A recovery reply has no firmware choice. Pick the restored
            # machine's default before retaining further operator edits.
            selected = (previous.firmware if previous and previous.action != "restore" and previous.firmware in boot_modes
                        else default_firmware(media, boot_modes))
            fields += (selected, "both" if len(boot_modes) == 2 else selected)
    elif boot_modes is not None:
        raise Refused("Choose a machine before selecting firmware.")
    # The store belongs to the backup even when the operator selects BIOS.
    # Keep the host's file identity and the firmware bytes out of the desk.
    if getattr(media, "variables_size", 0):
        fields += ("uefi-vars",)
    # Only a selected ISO can create a blank disk. An attached ISO
    # never changes the format of the saved disk it boots alongside.
    iso_source = storage == "temporary" and getattr(media, "kind", None) == "iso"
    if iso_source and previous and previous.storage == "create" and previous.disk_format == "qcow2":
        fields += ("qcow2",)
    if previous and previous.console == 1 and boot_modes is not None:
        options = (previous.relative, previous.gpu, previous.clipboard)
        if any(options):
            fields += ("linux-" + "".join(str(int(value)) for value in options),)
    choice = parse_setup(_display(command, scratch, fields), boot_modes=boot_modes, iso_source=iso_source)
    actions = {
        "temporary": {"choose", "start"},
        "saved": {"choose", "start", "snapshot", "archive", "save", "reset", "usage"},
        "snapshot": {"choose", "check", "restore", "archive", "usage"},
        "archive": {"choose", "check", "restore"},
    }[storage]
    if storage == "saved" and media.kind in ("raw", "qcow2"):
        actions.add("cdrom")
    modes = ("temporary", "create") if storage == "temporary" else (storage,)
    if choice and (choice.storage not in modes or choice.action not in actions):
        raise Refused("The settings response does not match the selected storage.")
    return choice


def review_folder(command, scratch, image, media, plan, kvm, assistant, choice, *, recheck=None):
    """A separate review can only edit the selected bundle's containing folder."""
    storage, fields = _settings(image, media, plan, kvm, assistant, choice)
    if storage not in ("saved", "snapshot") or storage != choice.storage or choice.action != "usage":
        raise Refused("Choose a saved machine or snapshot to review its folder.")
    with enclosing_folder(media.directory) as parent:
        location = folder_path(parent)
        usage = folder_usage(parent)
        extra = (image_label(location) or "/", usage.machines, usage.snapshots, usage.machine_bytes,
                 usage.snapshot_bytes, usage.limit_gib, usage.available_bytes)
        reply = _display(command, scratch, fields + extra)
        if reply == b"cancel\n":
            return None
        if reply == b"back\n":
            return ""
        match = re.fullmatch(rb"limit (0|[1-9][0-9]{0,4})\n", reply)
        if not match:
            raise Refused("The storage window did not confirm a valid limit.")
        limit = int(match[1])
        if recheck:
            recheck()
        if (folder_path(parent) != location or
                not os.path.samestat(os.stat("..", dir_fd=media.directory), os.fstat(parent))):
            raise StorageError("The selected folder moved. Reopen the machine or snapshot.")
        folder_usage(parent, limit_gib=limit, reviewed=usage)
        return f"Folder limit set to {limit} GiB." if limit else "Folder limit off."
