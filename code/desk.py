# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Serialized Linux owner of one display, one request pipe and one QEMU child."""

from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import time

from admission import authorize, build_admission
from monitor import MonitorError
from provider import Refused, launch


REVIEW_MS = 30_000


def now_ms():
    return time.monotonic_ns() // 1_000_000


@dataclass(frozen=True)
class Review:
    action: str
    subject: tuple
    expires: int


class Desk:
    def __init__(self, guest, worker, requests, emit, attended, connected):
        self.guest = guest
        self.worker = worker
        self.receipt = emit
        self.attended = attended
        self.connected = connected
        self.pipe = "open" if requests else "off"
        self.operator = f"uid.{os.getuid()}"
        self.agent = "pipe." + secrets.token_hex(8)
        self.session = secrets.token_hex(16)
        self.target = secrets.token_hex(5).upper()
        self.generation = 1
        self.revision = 1
        self.review = None
        self.notice = "-"
        self.state = "prelaunch"

    def subject(self, actor):
        principal = self.operator if actor == "person" else self.agent
        return (principal, actor, self.session, self.target, self.generation)

    def proposal(self, action, actor):
        return Review(action, self.subject(actor), now_ms() + REVIEW_MS)

    def emit(self, event, **fields):
        try:
            self.receipt(event, **fields)
        except (BrokenPipeError, BlockingIOError):
            self.pipe = "closed"

    def dispatch(self, proposal):
        # The exact child, current machine state and attended display must
        # survive the round trip through Dimension. There is no action queue.
        actor = proposal.subject[1]

        def resolve():
            if self.guest.process.poll() is not None or self.guest.state() != self.state:
                return None
            if actor == "agent" and (self.pipe != "open" or not self.connected()):
                return None
            if not self.attended():
                return None
            return self.subject(actor)

        def guard(before):
            return (before == self.state and resolve() == proposal.subject
                    and now_ms() < proposal.expires)

        action = proposal.action
        try:
            approved = authorize(self.worker, action, proposal.subject, resolve, proposal.expires)
        except MonitorError:
            raise
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            print(f"Fission admission unavailable: {exc}", file=sys.stderr)
            return False
        if not approved:
            return False
        try:
            self.state = self.guest.act(action, guard=guard)
        except Refused:
            return False
        if action in ("pause", "resume", "shutdown"):
            self.generation += 1
        return True

    def start(self):
        # Opening the desk is the operator's request to boot and view this image.
        for action in ("start", "status"):
            if not self.dispatch(self.proposal(action, "person")):
                raise Refused(f"Dimension refused the operator's {action} request.")

    def request(self, line):
        if self.pipe != "open" or self.review is not None:
            self.emit("denied")
            return
        if line not in (b"pause", b"resume", b"shutdown", b"status"):
            self.emit("denied")
            return
        self.review = self.proposal(line.decode("ascii"), "agent")
        self.revision += 1

    def cancel(self, notice):
        if self.review and self.review.subject[1] == "agent":
            self.emit("denied")
        self.review = None
        self.revision += 1
        self.notice = notice

    def observe(self):
        # The optional separate GTK console can also change machine state.
        # Invalidate any displayed request before publishing a fresh reading.
        state = self.guest.state()
        if state != self.state:
            self.cancel("Guest state changed. Previous requests expired.")
            self.generation += 1
            self.state = state
            if not self.dispatch(self.proposal("status", "person")):
                raise Refused("Unable to confirm the new guest state.")

    def input(self, line):
        revision, _, button = line.partition(b" ")
        if revision != str(self.revision).encode("ascii"):
            return
        if button == b"end":
            self.cancel("-")
            self.review = self.proposal("shutdown", "person")
            return
        if self.review:
            if button == b"deny":
                self.cancel("Request denied." if self.review.subject[1] == "agent" else "Cancelled.")
                return
            if button != b"allow":
                return
            decision = self.review
            # A rapid second click must not authorize the next request.
            if decision.expires - now_ms() > REVIEW_MS - 450:
                return
            self.review = None
        elif ((button == b"pause" and self.state == "running") or
              (button == b"resume" and self.state == "paused")):
            decision = self.proposal(button.decode("ascii"), "person")
        else:
            return

        self.revision += 1
        allowed = self.dispatch(decision)
        self.notice = "Action declined or expired."
        if allowed:
            self.notice = {"pause": "Guest paused.", "resume": "Guest resumed.",
                           "status": "Guest status shared once.", "shutdown": "-"}[decision.action]
        if decision.subject[1] == "agent":
            if not allowed:
                self.emit("denied")
            elif decision.action == "status":
                self.emit("completed", action="status", state=self.state)
            else:
                self.emit("completed", action=decision.action)

    def snapshot(self, plan):
        seconds = 0
        review = "none"
        if self.review:
            seconds = max(0, (self.review.expires - now_ms() + 999) // 1000)
            review = self.review.action if self.review.subject[1] == "agent" else "end"
        fields = (self.revision, plan["profile"], plan["memory_mib"], plan["cpus"],
                  plan["accelerator"], self.state, review, seconds, self.notice, self.pipe,
                  self.target, self.generation)
        return "|".join(map(str, fields))


class Lines:
    """Bound a pipe read, including unterminated lines and discarded suffixes."""

    def __init__(self, stream):
        self.fd = stream.fileno()
        self.buffer = bytearray()
        self.discard = False

    def read(self):
        chunk = os.read(self.fd, 256)
        if not chunk:
            return None
        self.buffer.extend(chunk)
        lines = []
        while b"\n" in self.buffer:
            line, _, self.buffer = self.buffer.partition(b"\n")
            lines.append(b"" if self.discard or len(line) > 64 else bytes(line))
            self.discard = False
        if len(self.buffer) > 64:
            self.discard = True
            self.buffer.clear()
        return lines


def publish(path, value):
    staging = path.with_suffix(".tmp")
    staging.write_text(value, encoding="ascii")
    staging.replace(path)


def channel_open():
    poller = select.poll()
    # HUP, ERR and NVAL are reported even when no events were requested.
    poller.register(sys.stdin, 0)
    poller.register(sys.stdout, 0)
    return not poller.poll(0)


def request_pipe():
    # A named FIFO can be reopened by another writer during the review.
    # Linux presents anonymous pipes as pipe:[inode] in the fd directory.
    return os.readlink(f"/proc/self/fd/{sys.stdin.fileno()}").startswith("pipe:[")


def control(desk, display, path, plan):
    ui = Lines(display.stdout)
    deadline = time.monotonic() + 15
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([ui.fd], [], [], remaining)[0]:
            raise RuntimeError("Timed out waiting for the Lambda display.")
        replies = ui.read()
        if replies == [b"ready"]:
            break
        if replies is None or replies:
            raise RuntimeError("The Lambda display did not confirm its first frame.")
    desk.start()
    caller = Lines(sys.stdin) if desk.pipe == "open" else None
    previous = None
    next_poll = now_ms() + 1000
    while desk.state != "stopped":
        if desk.guest.process.poll() is not None:
            if desk.review:
                desk.cancel("Guest exited.")
            if desk.guest.process.returncode:
                raise MonitorError("The guest process failed.")
            return
        if caller and (desk.pipe != "open" or not desk.connected()):
            desk.pipe = "closed"
            caller = None
            if desk.review and desk.review.subject[1] == "agent":
                desk.review = None
                desk.revision += 1
                desk.notice = "Request cancelled. Input closed."
        if desk.review and now_ms() >= desk.review.expires:
            desk.cancel("Request expired.")
        if now_ms() >= next_poll:
            desk.observe()
            next_poll = now_ms() + 1000
        frame = desk.snapshot(plan)
        if frame != previous:
            publish(path, frame)
            previous = frame
        # One proposal at a time. Lack of a receipt reader must never block
        # operator input. PIPE_BUF space suffices for one short receipt.
        inputs = [ui.fd]
        if caller and not desk.review and select.select([], [sys.stdout], [], 0)[1]:
            inputs.append(caller.fd)
        ready, _, _ = select.select(inputs, [], [], 0.1)
        if ui.fd in ready:
            lines = ui.read()
            if lines is None:
                raise RuntimeError("The Lambda display closed unexpectedly.")
            for line in lines:
                desk.input(line)
            continue
        if caller and caller.fd in ready:
            lines = caller.read()
            if lines is None:
                desk.pipe = "closed"
                caller = None
            elif lines:
                # A batch is not a sequence of approvals. Refuse the entire
                # batch as one invalid request, without displaying its text.
                desk.request(lines[0] if len(lines) == 1 else b"")


def run_desk(root, sdk, scratch, args, executable, media, plan, planner, emit):
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        raise Refused("The desktop needs a graphical display. Use run for a headless guest.")
    if args.requests and not request_pipe():
        raise Refused("Use --requests only with an anonymous input pipe on standard input.")
    scratch = Path(scratch).resolve()
    bundle = scratch / "display"
    worker = build_admission(root, sdk, scratch)
    subprocess.run(["bash", root / "code/desk-build.sh", bundle], check=True, timeout=120,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    binary = bundle / "desk.native"
    command = [binary] if binary.is_file() else [bundle / "desk", "--memory-mode=safe", "--"]
    path = scratch / "panel"
    command.extend([bundle / "linux-nested.so", root / "code/fission.nildata", path])
    with launch(executable, media, plan, planner, args.window) as guest:
        desk = Desk(guest, worker, args.requests, emit,
                    lambda: display.poll() is None, channel_open)
        publish(path, desk.snapshot(plan))
        display = subprocess.Popen(command, env=dict(os.environ, SDL_APP_NAME="Fission"),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0)
        try:
            control(desk, display, path, plan)
        finally:
            display.stdout.close()
            if display.poll() is None:
                display.terminate()
                try:
                    display.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    display.kill()
                    display.wait()
