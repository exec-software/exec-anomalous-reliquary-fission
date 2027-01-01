# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""One private Dimension worker for each attended, host-approved request."""

import os
from pathlib import Path
import re
import secrets
import select
import signal
import subprocess
import tempfile
import time

from toolchain import has_tools


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_MAX_INT = (1 << 63) - 1
_WORKER_MS = 3000
NAVIGATION_KEYS = {f"key-{key}": key for key in ("up", "down", "left", "right", "esc", "enter")}


def _now():
    return time.monotonic_ns() // 1_000_000


def _stop(process):
    # The Dimension build also starts compiler children. A timeout must not
    # leave them writing to the session's temporary directory.
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Could not reap the admission process.") from exc


def _build_step(command, sdk, artifact):
    with tempfile.TemporaryFile(dir=artifact.parent) as errors:
        build = subprocess.Popen(
            command, cwd=artifact.parent,
            env=dict(os.environ, NIL_SDK=str(sdk)), start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
        )
        try:
            if build.wait(timeout=90) or not artifact.is_file():
                errors.seek(max(0, errors.tell() - 2048))
                detail = errors.read(2048).decode(errors="replace").strip()
                raise RuntimeError(f"Admission build failed in {command[0].name}. {detail}")
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Admission build timed out in {command[0].name}.") from exc
        finally:
            _stop(build)


def _compile(root, sdk, directory):
    kit = Path(os.getenv("DIMENSION_ROOT") or root.parent / "exec-anomalous-dimension").resolve()
    source = kit / "code/anomalous.inventory/open.ny"
    if not source.is_file() or "pub fn check_inventory_receipt(" not in source.read_text():
        raise RuntimeError("Set DIMENSION_ROOT to a Dimension SDK with inventory admission receipts.")
    artifact = directory / "approval.nil"
    _build_step([kit / "dimension", "build", root / "code/approval.ny", artifact,
                 "anomalous.inventory"], sdk, artifact)
    return artifact


def _tools(sdk, *, native):
    tools = ["nilcompiler", "nilinterpreter"]
    if native:
        tools.extend(("nilassembler", "nillinker"))
    if not sdk or not has_tools(Path(sdk), *tools):
        raise RuntimeError("Set NIL_SDK to a directory containing " + ", ".join(tools) + ".")
    return Path(sdk).resolve()


def build_native_admission(root: Path, sdk: Path, output: Path) -> Path:
    """Build a Linux worker invoked as [executable, declaration], without the SDK."""
    sdk = _tools(sdk, native=True)
    output = Path(output).absolute()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".approval-") as staging:
        directory = Path(staging)
        # Dimension's .o target is freestanding. Assemble the checked hosted
        # program here so it links against the Linux runtime instead.
        program = _compile(Path(root).resolve(), sdk, directory)
        obj = directory / "approval.o"
        executable = directory / "approval.native"
        _build_step([sdk / "nilassembler", "-o", obj, program], sdk, obj)
        _build_step([sdk / "nillinker", "-o", executable, obj], sdk, executable)
        if not os.access(executable, os.X_OK):
            raise RuntimeError("The native admission worker is not executable.")
        return executable.replace(output)


def build_admission(root: Path, sdk: Path, scratch: Path) -> list:
    """Select one hosted worker. A failed native build never falls back to the VM."""
    root = Path(root).resolve()
    scratch = Path(scratch).resolve()
    declaration = root / "code/fission.nildata"
    runtime = os.getenv("FISSION_APPROVAL_RUNTIME", "vm")
    if runtime == "native":
        return [build_native_admission(root, sdk, scratch / "approval.native"), declaration]
    if runtime != "vm":
        raise RuntimeError("FISSION_APPROVAL_RUNTIME must be vm or native.")
    sdk = _tools(sdk, native=False)
    program = _compile(root, sdk, scratch)
    return [sdk / "nilinterpreter", "--no-ai", "--strict-bounds", program, "--", declaration]


def _valid_subject(subject):
    if type(subject) is not tuple or len(subject) != 6:
        return False
    principal, actor, session, target, generation, incarnation = subject
    return (type(actor) is str and actor in ("person", "agent")
            and all(type(v) is str and _ID.fullmatch(v)
                    for v in (principal, session, target, incarnation))
            and type(generation) is int and 0 < generation <= _MAX_INT)


def _exchange(worker, line, expected, deadline):
    # Both requests together fit in a Linux pipe. A nonblocking atomic write
    # lets the worker fail without hanging the UI. Accept one exact reply.
    wire = (line + "\n").encode("ascii")
    if _now() >= deadline or os.write(worker.stdin.fileno(), wire) != len(wire):
        raise RuntimeError("Admission request timed out or was incomplete.")
    reply = bytearray()
    limit = max(len(expected), len(b"denied\n"))
    poller = select.poll()
    poller.register(worker.stdout, select.POLLIN)
    while b"\n" not in reply:
        remaining = deadline - _now()
        if remaining <= 0 or not poller.poll(remaining):
            raise RuntimeError("Admission worker timed out.")
        chunk = os.read(worker.stdout.fileno(), limit + 1 - len(reply))
        if not chunk or len(reply) + len(chunk) > limit:
            raise RuntimeError("Invalid admission reply.")
        reply.extend(chunk)
    if reply == b"denied\n":
        return False
    if reply != expected:
        raise RuntimeError("Unexpected admission reply.")
    return True


def authorize(command, action, subject, resolve, expires, *, on_receipt=None, pass_fds=()) -> bool:
    """Consume an explicit approval under the caller's serialized session lock.

    resolve() returns the live attended subject, or None if approval is stale.
    Only the immediate dispatch of this action may use a True result.
    """
    if (type(action) is not str or not _valid_subject(subject)
            or type(expires) is not int or not _now() < expires <= _MAX_INT):
        return False
    if action in NAVIGATION_KEYS:
        if subject[1] != "agent":
            return False
    elif action not in ("status", "start", "pause", "resume", "shutdown"):
        return False
    current = resolve()
    if not _valid_subject(current) or current != subject or _now() >= expires:
        return False

    scope = " ".join((action, *subject[:4], str(subject[4])))
    # One private session per action. The public receipt tag is unrelated
    # to the provider incarnation, caller and selected guest.
    tag = secrets.token_hex(16)
    deadline = _now() + _WORKER_MS
    worker = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        bufsize=0, start_new_session=True, pass_fds=pass_fds,
    )
    try:
        os.set_blocking(worker.stdin.fileno(), False)
        os.set_blocking(worker.stdout.fileno(), False)
        now = _now()
        allowed = False
        issue = f"issue {scope} {now} {expires} {subject[5]} {tag}"
        if now < expires and _exchange(worker, issue, b"issued\n", deadline):
            live = resolve()
            now = _now()
            if not _valid_subject(live) or live != subject or now >= expires:
                _exchange(worker, "revoke", b"revoked\n", deadline)
            else:
                # Only the trusted host can attest attendance after its live check.
                consume = f"consume {scope} {now} 1 {live[5]} {tag}"
                expected = f"allowed {tag} 1\n".encode("ascii")
                allowed = _exchange(worker, consume, expected, deadline)
        worker.stdin.close()
        if worker.wait(timeout=max(0, deadline - _now()) / 1000) or os.read(worker.stdout.fileno(), 1):
            raise RuntimeError("Admission worker did not finish cleanly.")
        if not allowed or _now() >= expires:
            return False
        # Expose the public tag only after the exact terminal reply, clean
        # exit and EOF. Recording may take time. Never extend the deadline.
        if on_receipt is not None and not on_receipt(tag):
            return False
        return _now() < expires
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Admission worker did not exit on EOF.") from exc
    finally:
        worker.stdin.close()
        worker.stdout.close()
        _stop(worker)
