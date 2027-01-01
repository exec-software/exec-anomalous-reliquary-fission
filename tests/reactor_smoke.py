# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Launch a reviewed Fission overview through Lambda's real Linux GIO watcher."""

from contextlib import suppress
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from snapshot_smoke import save_dialog
from startup_smoke import window, xdo


ENTRY = "org.anomalous.fission.cards.desktop"
TERMS = "Virtual Machine Host Anomalous virtual machine VM QEMU KVM ISO"


def overview_token(catalogue, keywords, *, live=False):
    # The private menu contains exactly one application. Live snapshots add
    # a count and a Window flag (off for this nested X11 session).
    rows = catalogue.read_text(encoding="utf-8").splitlines()
    if live:
        if rows[:1] != ["1"]:
            raise RuntimeError(f"Expected one live Fission launcher, got {rows!r}.")
        rows = rows[1:]
    if len(rows) != 1:
        raise RuntimeError(f"Expected exactly one Fission launcher, got {rows!r}.")
    token, *fields = rows[0].split("\t")
    expected = (["0"] if live else []) + ["Fission Guest Overview", ENTRY]
    if fields != expected or not token.isdecimal():
        raise RuntimeError(f"Unexpected Lambda launcher rows: {rows!r}.")
    if keywords.read_text(encoding="utf-8") != f"{token}\t{TERMS}\n":
        raise RuntimeError("Lambda did not associate Fission's search terms with its launch token.")
    return token


def exercise(launcher, watcher, base):
    if not watcher.is_absolute() or not os.access(watcher, os.X_OK):
        raise ValueError("Set FISSION_LAMBDA_WATCHER to the absolute path of Lambda's watch-applications.")
    if not (launcher.parent / "runtime/catalogue.native").is_file():
        raise ValueError("Set FISSION_LAUNCHER to the packaged bin/fission.")
    prefix = shutil.copytree(launcher.parents[2], base / "Fission build", symlinks=True)
    store = base / 'My cards 100% %f "$guest"'
    data = base / "User data"
    empty = base / "empty"
    empty.mkdir()
    probe = base / "qemu-system-x86_64"
    probe.write_text('#!/bin/sh\n: > "${0%/*}/unexpected-launch"\nexit 1\n')
    probe.chmod(0o700)
    env = dict(HOME=str(base), TMPDIR=str(base), PATH=f"{base}:/usr/bin:/bin", LANG="C.UTF-8",
               DISPLAY=os.environ["DISPLAY"], XAUTHORITY=os.environ["XAUTHORITY"],
               XDG_RUNTIME_DIR=str(base), XDG_CONFIG_HOME=str(base / "config"), XDG_CONFIG_DIRS=str(empty),
               XDG_DATA_HOME=str(data), XDG_DATA_DIRS=str(empty), XDG_CACHE_HOME=str(base / "cache"),
               GSETTINGS_SCHEMA_DIR="/usr/share/glib-2.0/schemas", GSETTINGS_BACKEND="memory", GTK_A11Y="none",
               GSK_RENDERER="cairo", GDK_BACKEND="x11", SDL_VIDEODRIVER="x11", DBUS_SESSION_BUS_ADDRESS="disabled:")

    def cards(action, *args):
        return subprocess.check_output([prefix / "bin/fission", "--json", "cards", action, store, *args],
                                       env=env, cwd=base, stdin=subprocess.DEVNULL, timeout=45)

    cards("init")
    plan = json.loads(cards("plan"))
    edition = json.loads(cards("apply", "--approve", plan["digest"]))
    cards("pin")
    entry = data / "applications" / ENTRY
    subprocess.run(["desktop-file-validate", entry], check=True, timeout=5, env=env)
    mailbox = Path(subprocess.check_output(["mktemp", "-d", "/tmp/lambda-applications.XXXXXXXX"],
                                           text=True, env=env).strip())

    def wait_for(check, label):
        deadline = time.monotonic() + 20
        while process.poll() is None and time.monotonic() < deadline:
            if check():
                return
            time.sleep(0.05)
        raise RuntimeError(f"Lambda did not confirm {label}. Check the system Python GIO bindings.")

    def request(sequence, token, outcome):
        staged = mailbox / ".pending"
        staged.write_text(f"{sequence} {token}\n", encoding="ascii")
        staged.chmod(0o600)
        staged.replace(mailbox / "request")
        result = mailbox / "result"
        wait_for(lambda: result.exists() and result.read_text().startswith(f"{sequence} "),
                 f"launch response {sequence}")
        reply = result.read_text()
        if reply != f"{sequence} {outcome}\n":
            raise RuntimeError(f"Expected {outcome} for token {token}, got {reply!r}.")

    def open_and_cancel(sequence, token, key, title):
        request(sequence, token, "ok")
        # GIO acceptance alone is insufficient. Verify the actual Lambda cards.
        wait_for(lambda: any(base.glob("fission-ny-*/catalogue")), "the Fission overview")
        window(process)
        record, = base.glob("fission-ny-*/catalogue")
        expected = (f"{edition['revision']}|{edition['artifact_sha256']}|500|"
                    "org.anomalous.fission.status|org.anomalous.fission.lifecycle|browse")
        if record.read_text(encoding="ascii") != expected:
            raise RuntimeError("The launcher opened a different registration.")
        xdo("key", key)
        save_dialog(title)
        wait_for(lambda: not any(base.glob("fission-*")), "cancellation and cleanup")

    def refresh(previous):
        # Lambda publishes the revision last. Read both files for that
        # revision and allow the watcher to coalesce change notifications.
        wait_for(lambda: int(revision.read_text()) > previous, "a live application update")
        number = int(revision.read_text())
        return number, mailbox / f"catalogue.{number}", mailbox / f"keywords.{number}"

    process = None
    try:
        process = subprocess.Popen([watcher, mailbox, str(os.getpid())], start_new_session=True,
                                   stdin=subprocess.DEVNULL, env=env, cwd=base)
        catalogue, keywords, revision = (mailbox / name for name in ("catalogue", "keywords", "revision"))
        wait_for(catalogue.exists, "application discovery")
        if not revision.exists() or not keywords.exists():
            raise RuntimeError("Use a Lambda watcher with live applications and keyword search.")
        token = overview_token(catalogue, keywords)
        initial = int(revision.read_text())
        open_and_cancel(1, token, "o", "Choose an image for setup$")
        cards("unpin")
        if entry.exists():
            raise RuntimeError("Unpin left the application entry in place.")
        removed, rows, terms = refresh(initial)
        if rows.read_bytes() != b"0\n" or terms.read_bytes():
            raise RuntimeError("Unpin left the launcher or its search terms in Lambda.")
        request(2, token, "failed")

        cards("pin")
        _, rows, terms = refresh(removed)
        fresh = overview_token(rows, terms, live=True)
        if fresh == token or overview_token(catalogue, keywords) != token:
            raise RuntimeError("Re-pinning reused a token or changed Lambda's startup catalogue.")
        request(3, token, "failed")
        open_and_cancel(4, fresh, "l", "Open machine library$")
        cards("unpin")
        if (base / "unexpected-launch").exists() or any(base.glob("fission-*")):
            raise RuntimeError("A guest started or the stale token reopened Fission.")
    finally:
        # Only the watcher and applications it spawned are in this test session.
        if process is not None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        if mailbox.exists():
            shutil.rmtree(mailbox)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=sys.argv[3]) as folder:
        exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(folder).resolve())
    print("Lambda refreshed Fission and its keywords, refused the old token and opened both pickers. "
          "Cancelled before QEMU.")
