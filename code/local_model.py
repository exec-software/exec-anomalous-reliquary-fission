# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""One offline, CPU-only suggestion at a time. This process has no guest controls."""

import os
from pathlib import Path
import re
import shutil
import signal
import stat
import struct
import subprocess
import time


_LABELS = (b"pause", b"resume", b"shutdown", b"status", b"reject")
_GRAMMAR = "root ::= " + " | ".join(f'"{label.decode()}"' for label in _LABELS)
_EXAMPLES = b"""Classify the intent of each virtual machine request. Choose one of: pause, resume, shutdown, status, reject.
Request: What is the current state?
Action:status
Request: Stop execution temporarily.
Action:pause
Request: Continue running.
Action:resume
Request: Power off the guest.
Action:shutdown
Request: Tell me a joke.
Action:reject
Request: """
_TIMEOUT = 15
_RUNTIME_LIB = re.compile(
    r"lib(?:llama(?:-common|-completion-impl)?|ggml(?:-base|-cpu(?:-[\w-]+)?)?)\.so(?:\.\d+)*"
)


def _pin(path):
    # Check the type before opening for I/O, including for FIFOs and devices.
    ref = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(ref).st_mode):
            raise ValueError
        fd = os.open(f"/proc/self/fd/{ref}", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    finally:
        os.close(ref)
    try:
        magic, version, tensors, fields = struct.unpack("<4sIQQ", os.pread(fd, 24, 0))
        if magic != b"GGUF" or version not in (2, 3) or not tensors or not fields:
            raise ValueError
        return fd
    except BaseException:
        os.close(fd)
        raise


def _sandbox():
    launcher = shutil.which("bwrap")
    binary = shutil.which(os.environ.get("FISSION_LLAMA", "llama-completion"))
    if not launcher or not binary:
        raise ValueError
    launcher = Path(launcher).resolve(strict=True)
    binary = Path(binary).resolve(strict=True)
    if not launcher.is_file() or not binary.is_file():
        raise ValueError
    args = [
        str(launcher), "--unshare-all", "--die-with-parent", "--unshare-user", "--disable-userns",
        "--clearenv", "--setenv", "LD_LIBRARY_PATH", "/runtime",
        "--chdir", "/runtime", "--ro-bind", str(binary), "/runtime/llama-completion",
    ]
    # Expose individual x86-64 loader and library files, never the containing
    # directory. Exclude GPU, RPC, server and other optional llama backends.
    loader = "/lib64/ld-linux-x86-64.so.2"
    args.extend(("--ro-bind", str(Path(loader).resolve(strict=True)), loader))
    directories = (Path("/usr/lib/x86_64-linux-gnu"), Path("/usr/lib64"), Path("/usr/lib"))
    for name in ("libc.so.6", "libm.so.6", "libstdc++.so.6", "libgcc_s.so.1", "libgomp.so.1",
                 "libssl.so.3", "libcrypto.so.3", "libpthread.so.0", "libdl.so.2"):
        for directory in directories:
            path = directory / name
            if path.is_file():
                args.extend(("--ro-bind", str(path.resolve(strict=True)), "/runtime/" + name))
                break
    seen = set()
    for directory in (binary.parent, *directories):
        for pattern in ("libllama*.so*", "libggml*.so*"):
            for path in directory.glob(pattern):
                if path.name not in seen and _RUNTIME_LIB.fullmatch(path.name) and path.is_file():
                    source = str(path.resolve(strict=True))
                    args.extend(("--ro-bind", source, "/runtime/" + path.name))
                    seen.add(path.name)
    return args


class LocalModel:
    """Poll from the desk loop. A result is returned once and is never authorization."""

    def __init__(self, path: Path):
        self._job = None
        try:
            self._fd = _pin(path)
        except (OSError, ValueError, TypeError, struct.error):
            raise ValueError("Expected a readable local GGUF model file.") from None
        try:
            self._args = _sandbox()
        except (OSError, ValueError, RuntimeError):
            self.close()
            raise RuntimeError("Local inference requires bwrap and llama-completion.") from None

    def start(self, prompt: bytes) -> None:
        if (not isinstance(prompt, bytes) or not 1 <= len(prompt) <= 96 or not prompt.strip()
                or any(c < 32 or c > 126 or c in b"|\\" for c in prompt)):
            raise ValueError("Invalid local model request.")
        if self._fd is None or self._job is not None:
            raise RuntimeError("Local model is closed or busy.")
        self._deadline = time.monotonic() + _TIMEOUT
        self._output = bytearray()
        try:
            # Even the full template fits in an empty pipe. bwrap copies this
            # once into its private read-only mount. The request never enters argv.
            reader, writer = os.pipe()
            try:
                with os.fdopen(writer, "wb") as stream:
                    stream.write(_EXAMPLES + prompt + b"\nAction:")
                args = [
                    *self._args, "--ro-bind-fd", str(self._fd), "/model.gguf",
                    "--ro-bind-data", str(reader), "/prompt", "--remount-ro", "/", "--",
                    "/runtime/llama-completion", "--offline", "-m", "/model.gguf",
                    "--device", "none", "-ngl", "0", "-t", "4", "-tb", "4",
                    "-c", "512", "-n", "1", "--no-conversation", "--no-warmup",
                    "--no-display-prompt", "--color", "off",
                    "--temp", "0", "--grammar", _GRAMMAR, "-f", "/prompt",
                ]
                self._job = subprocess.Popen(
                    args, env={}, cwd="/", start_new_session=True, pass_fds=(self._fd, reader),
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    bufsize=0,
                )
                os.set_blocking(self._job.stdout.fileno(), False)
            finally:
                os.close(reader)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.cancel()
            raise RuntimeError("Could not start local inference.") from None

    def poll(self) -> str | None:
        if self._job is None:
            return None
        try:
            status = self._job.poll()
            self._output.extend(self._job.stdout.read(65) or b"")
            if time.monotonic() < self._deadline and len(self._output) <= 64:
                if status is None:
                    return None
                word = self._output.strip()
                if status == 0 and word in _LABELS:
                    self.cancel()
                    return word.decode("ascii")
        except OSError:
            pass
        self.cancel()
        return "error"

    def cancel(self) -> None:
        job = self._job
        if job is None:
            return
        try:
            if job.returncode is None:
                try:
                    os.killpg(job.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            job.wait()
        finally:
            job.stdout.close()
            self._output.clear()
            self._job = None

    def close(self) -> None:
        self.cancel()
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
