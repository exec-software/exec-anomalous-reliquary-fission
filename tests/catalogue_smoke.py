# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Check a relocated Fission catalogue in fresh processes without a desktop or VM."""

import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile


PACKAGE = "org.anomalous.fission"
STATUS = "place." + PACKAGE + ".status"
LIFECYCLE = "place." + PACKAGE + ".lifecycle"
COMMANDS = ["create." + PACKAGE, "preset." + PACKAGE, STATUS, LIFECYCLE]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def exercise(source, work):
    prefix = Path(shutil.copytree(source, work / "First build", symlinks=True))
    library = prefix / "lib/fission"
    for directory in (prefix / "lib", library, library / "code", library / "runtime"):
        require(directory.is_dir() and not directory.is_symlink(), "Expected a regular package directory")
    require((prefix / "bin/fission").resolve() == library / "fission", "Launcher points outside the copy")
    store = work / "Private catalogue"
    record = store / "inventory.bin"
    entry = work / ".local/share/applications/org.anomalous.fission.cards.desktop"
    # Only the launcher interpreter is on PATH. Never inherit display, SDK or model settings.
    tools = work / "tools"
    tools.mkdir()
    (tools / "python3").symlink_to(sys.executable)
    env = {"PATH": str(tools), "HOME": str(work), "TMPDIR": str(work)}

    def cards(operation, *options, refuse=False):
        before = record.read_bytes() if record.exists() else None
        result = subprocess.run([prefix / "bin/fission", "--json", "cards", operation, store, *options],
                                stdin=subprocess.DEVNULL, cwd=work, env=env, capture_output=True,
                                text=True, timeout=45)
        if refuse or operation in ("list", "plan", "pin", "unpin"):
            after = record.read_bytes() if record.exists() else None
            require(before == after, f"Unexpected inventory change during {operation}")
        if refuse:
            require(result.returncode in (1, 2) and not result.stdout and "Traceback" not in result.stderr,
                    f"Expected clean refusal of {operation}, got {result}")
            return result.stderr
        require(result.returncode == 0, f"{operation} failed: {result.stderr}")
        row = json.loads(result.stdout)
        if operation in ("pin", "unpin"):
            require(row == {"event": "launcher", "operation": operation, "path": str(entry)},
                    f"Unexpected shortcut result: {row}")
            return row
        require(row["event"] == "catalogue" and row["operation"] == operation, f"Wrong response: {row}")
        require(type(row["revision"]) is int and re.fullmatch("[a-f0-9]{64}", row["digest"]),
                f"Invalid revision or digest: {row}")
        artifact = row["artifact_sha256"]
        require(artifact is None or re.fullmatch("[a-f0-9]{64}", artifact), f"Invalid measurement: {row}")
        if operation != "list" or artifact is None:
            require(row["divider"] == 0 and row["commands"] == [], f"Unexpected active menu: {row}")
        else:
            require(row["divider"] == 500, f"Missing two-column placement: {row}")
        return row

    def review(proposal, revision, *options):
        accepted = cards("apply", "--approve", proposal["digest"], *options)
        require(accepted["digest"] == proposal["digest"] and accepted["revision"] == revision,
                f"Unexpected approval result: {accepted}")
        require(accepted["artifact_sha256"] == proposal["artifact_sha256"], "Replaced the reviewed edition")
        return accepted

    def menu(expected, *options, commands=COMMANDS):
        row = cards("list", *options)
        for key in ("revision", "digest", "artifact_sha256"):
            require(row[key] == expected[key], f"Wrong {key} after reopening the catalogue")
        require(row["commands"] == commands, f"Wrong Reactor commands: {row}")

    cards("list", refuse=True)
    require(not store.exists(), "A missing catalogue was silently created")
    empty = cards("init")
    require(empty["revision"] == 0 and empty["artifact_sha256"] is None, "Expected an empty inventory")
    require(stat.S_IMODE(store.stat().st_mode) == 0o700, "Catalogue directory is not private")
    for file in (record, store / "inventory.lock"):
        mode = file.lstat().st_mode
        require(stat.S_ISREG(mode) and stat.S_IMODE(mode) == 0o600, "Expected private inventory files")
    cards("init", refuse=True)
    menu(empty, commands=[])
    cards("open", refuse=True)
    cards("pin", refuse=True)
    require(not entry.exists(), "An empty registration published an overview")
    cards("list", "--search", "vm\nstatus", refuse=True)
    cards("list", "--search", "a" * 97, refuse=True)
    store.chmod(0o750)
    cards("list", refuse=True)
    store.chmod(0o700)
    record.chmod(0o640)
    cards("plan", refuse=True)
    record.chmod(0o600)
    plan = cards("plan")
    require(plan["artifact_sha256"] and plan["digest"] != empty["digest"], "Missing new edition")
    menu(empty, commands=[])

    # Changing a host file after preview must invalidate the original proposal.
    prefix = prefix.rename(work / "Relocated Fission")
    library = prefix / "lib/fission"
    settings = library / "runtime/preferences.native"
    require(not settings.is_symlink(), "Unexpected indirect settings worker")
    original = settings.read_bytes()
    settings.write_bytes(original + b"\0")
    cards("apply", "--approve", plan["digest"], refuse=True)
    settings.write_bytes(original)
    menu(empty, commands=[])
    installed = review(plan, 1)
    cards("apply", "--approve", plan["digest"], refuse=True)
    menu(installed)
    menu(installed, "--search", "vm", commands=[STATUS, LIFECYCLE])
    menu(installed, "--search", "pause", commands=[LIFECYCLE])
    menu(installed, "--search", "status", commands=[STATUS])
    menu(installed, "--search", "no-such-card", commands=[])

    # These files were added after Dimension's original inventory example.
    for relative in ("code/resources.py", "code/bundle.py", "code/storage.py", "code/launcher.py",
                     "runtime/preferences.native"):
        path = library / relative
        require(not path.is_symlink(), f"Expected a regular file at {relative}")
        original = path.read_bytes()
        path.write_bytes(original + (b"\n# changed build\n" if path.suffix == ".py" else b"\0"))
        cards("list", refuse=True)
        path.write_bytes(original)
    menu(installed)

    extra = library / "runtime/other"
    extra.touch()
    cards("plan", refuse=True)
    extra.unlink()
    mode = settings.stat().st_mode
    settings.chmod(0o644)
    cards("plan", refuse=True)
    settings.chmod(mode)

    # Even identical bytes behind a new link are not a regular packaged file.
    elsewhere = settings.rename(work / "other worker")
    settings.symlink_to(elsewhere)
    cards("list", refuse=True)
    settings.unlink()
    elsewhere.rename(settings)

    # A damaged declaration cannot be reviewed as a legitimate update.
    declaration = library / "code/fission.nildata"
    require(not declaration.is_symlink(), "Unexpected indirect declaration")
    original = declaration.read_bytes()
    declaration.write_bytes(original[:40])
    cards("plan", refuse=True)
    cards("list", refuse=True)
    # A second valid view would expose a fifth Reactor command.
    head, separator, view = original.partition(b"  views is an array\n")
    end = b"  end array\nend object\n"
    require(separator and view.endswith(end), "Missing the overview fixture")
    extra_view = view.removesuffix(end).replace(b'"overview"', b'"debug"').replace(
        b"default is true", b"default is false")
    declaration.write_bytes(head + separator + view.removesuffix(end) + extra_view + end)
    cards("plan", refuse=True)
    declaration.write_bytes(original)
    menu(installed)

    old_removal = cards("plan", "--withdraw")
    with (library / "code/storage.py").open("ab") as stream:
        stream.write(b"\n# revised edition at the same application version\n")
    replacement = cards("plan")
    require(replacement["artifact_sha256"] != installed["artifact_sha256"], "Host update was not measured")
    updated = review(replacement, 2)
    cards("apply", "--withdraw", "--approve", old_removal["digest"], refuse=True)
    menu(updated)
    cards("pin")
    before = entry.read_bytes()
    binding = re.search(rb"--binding ([0-9a-f]{64})\n", before)[1].decode("ascii")
    dispatch = ("launch", "--binding", binding)
    require("graphical session" in cards(*dispatch, refuse=True), "A valid shortcut did not reach setup")
    for extra in (["image.img"], ["--assistant", "local.gguf"], ["--requests"], ["--record", "log"]):
        require("unrecognized arguments" in cards(*dispatch, *extra, refuse=True),
                "The launcher accepted additional guest or assistant arguments")
    settings.write_bytes(settings.read_bytes() + b"\0")
    require("graphical session" not in cards(*dispatch, refuse=True), "Launched a changed package")
    settings.write_bytes(settings.read_bytes()[:-1])
    removal = cards("plan", "--withdraw")
    menu(updated)
    cards("apply", "--approve", removal["digest"], refuse=True)
    withdrawn = review(removal, 3, "--withdraw")
    require(withdrawn["artifact_sha256"] is None, "Withdrawal retained an installed edition")
    menu(withdrawn, commands=[])
    cards("apply", "--approve", replacement["digest"], refuse=True)
    require("catalogue is empty" in cards(*dispatch, refuse=True), "A withdrawn launcher reached setup")
    reinstalled = review(cards("plan"), 4)
    require(reinstalled["artifact_sha256"] == updated["artifact_sha256"], "Expected the same build")
    require("registration changed" in cards(*dispatch, refuse=True), "Reinstall revived a pinned launcher")
    cards("pin", refuse=True)
    require(entry.read_bytes() == before, "A new edition silently replaced the old shortcut")
    cards("unpin")
    cards("pin")
    require(entry.read_bytes() != before, "Re-pinning kept the old edition")
    review(cards("plan", "--withdraw"), 5, "--withdraw")
    cards("unpin")
    require(not entry.exists(), "Withdrawal prevented removal of the stale launcher")

    record.write_bytes(record.read_bytes()[:-1])
    for operation in ("list", "plan", "init"):
        cards(operation, refuse=True)
    print("Verified catalogue, relocation, placement, search, launcher, update, withdrawal and identical reinstall.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: catalogue_smoke.py PACKAGED_PREFIX")
    with tempfile.TemporaryDirectory() as temp:
        exercise(Path(sys.argv[1]).resolve(), Path(temp))
