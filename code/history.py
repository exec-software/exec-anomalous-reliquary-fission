# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Private observations of assistant reviews. Never an input to admission."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import re
import secrets

from bundle import _CREATE, _directory, _file, _private, folder_path


LIMIT = 256
_MAX_BYTES = 65536
_HEADER = re.compile(r"fission\.history\.v1 ([A-F0-9]{10}) (local|pipe)")
_OFFER = re.compile(r"review ([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}) "
                    r"([1-9][0-9]{0,18}) (status|pause|resume|shutdown|key-(?:up|down|left|right|esc|enter))")
_STAMP = "%Y-%m-%d %H:%M:%S"


@dataclass
class Entry:
    time: str
    generation: int
    action: str
    decision: str = "pending"
    outcome: str = "none"
    tag: str | None = None


@dataclass
class History:
    guest: str
    source: str
    entries: list[Entry] = field(default_factory=list)

    def accept(self, line):
        # A valid prefix may end between any two steps after an interruption.
        last = self.entries[-1] if self.entries else None
        if not last or (last.decision != "pending" and last.outcome != "unconfirmed"):
            match = _OFFER.fullmatch(line)
            if match and len(self.entries) < LIMIT:
                stamp, generation, action = match.groups()
                if action.startswith("key-") and self.source != "pipe":
                    raise ValueError("Guest key requests require a request pipe.")
                datetime.strptime(stamp, _STAMP)
                if (not last or last.generation <= int(generation)) and int(generation) < 2**63:
                    self.entries.append(Entry(stamp, int(generation), action))
                    return
        elif last.decision == "pending":
            if line in ("allowed", "denied", "expired", "cancelled"):
                last.decision = line
                if line == "allowed":
                    last.outcome = "unconfirmed"
                return
        elif line == "blocked":
            last.outcome = line
            return
        elif last.tag is None:
            receipt = re.fullmatch(r"receipt ([0-9a-f]{32})", line)
            if receipt and all(entry.tag != receipt[1] for entry in self.entries):
                last.tag = receipt[1]
                return
        elif line == "completed" or (line == "requested" and last.action == "shutdown"):
            last.outcome = line
            return
        raise ValueError("Invalid or out-of-order assistant history.")

    def panel(self):
        # No user text, path or receipt tag crosses the display boundary.
        rows = [f"{self.guest}|{self.source}"]
        for row in self.entries:
            rows.append(f"{row.time}|{row.generation}|{row.action}|{row.decision}|{row.outcome}")
        return "\n".join(rows)

    def describe(self):
        source = "local model" if self.source == "local" else "request pipe"
        print(f"Guest {self.guest}  /  {source}  /  {len(self.entries)} reviews")
        if self.entries:
            print("UTC                  Gen  Action     Decision   Outcome      Dimension tag")
        for row in self.entries:
            print(f"{row.time}  {row.generation:>3}  {row.action:<9}  {row.decision:<9}  "
                  f"{row.outcome:<11}  {row.tag or '-'}")


def _check_folder(directory):
    folder_path(directory)
    try:
        _private(directory, directory=True)
    except ValueError:
        raise ValueError("Use a private history folder you own with mode 0700.") from None


def read_history(path):
    with _directory(path.parent) as directory:
        _check_folder(directory)
        with _file(directory, path.name, os.O_RDONLY) as fd:
            # Read the observed prefix. A live reader must never delay a
            # decision or stop the exclusive writer from appending.
            size = os.fstat(fd).st_size
            raw = os.pread(fd, min(size, _MAX_BYTES), 0)
            if len(raw) != size or not raw.endswith(b"\n"):
                raise ValueError("Incomplete or oversized assistant history.")
    header, *events = raw[:-1].decode("ascii").split("\n")
    match = _HEADER.fullmatch(header)
    if not match or len(events) > 4 * LIMIT:
        raise ValueError("Invalid assistant history.")
    result = History(*match.groups())
    for event in events:
        result.accept(event)
    return result


class Recorder:
    """A single host writes complete event lines, each durable before returning."""

    def __init__(self, directory, name, fd, source):
        self.directory = directory
        self.name = name
        self.fd = fd
        self.size = 0
        self.history = History(secrets.token_hex(5).upper(), source)
        self._append(f"fission.history.v1 {self.history.guest} {source}")
        os.fsync(directory)

    def _append(self, line):
        data = (line + "\n").encode("ascii")
        _check_folder(self.directory)
        current = _private(self.fd)
        visible = os.stat(self.name, dir_fd=self.directory, follow_symlinks=False)
        if current.st_size != self.size or not os.path.samestat(current, visible):
            raise ValueError("The assistant history changed.")
        if os.write(self.fd, data) != len(data):
            raise OSError("Incomplete history write.")
        os.fsync(self.fd)
        self.size += len(data)

    def event(self, line):
        self.history.accept(line)
        self._append(line)

    def review(self, generation, action):
        stamp = datetime.now(timezone.utc).strftime(_STAMP)
        self.event(f"review {stamp} {generation} {action}")


@contextmanager
def recording(path, source):
    if path is None:
        yield None
        return
    if source not in ("pipe", "local"):
        raise ValueError("Recording requires an assistant.")
    with _directory(path.parent) as directory:
        _check_folder(directory)
        fd = os.open(path.name, _CREATE | os.O_WRONLY | os.O_APPEND, 0o600, dir_fd=directory)
        try:
            yield Recorder(directory, path.name, fd, source)
        finally:
            os.close(fd)
