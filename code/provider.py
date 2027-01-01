# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Linux-only host for one QEMU child. No listener or persistent guest ID."""

import ctypes
import json
import os
import resource
import secrets
import select
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from machine import Machine, check_variables, saved_variables
from media import QCOW_METADATA_BYTES, check_source, qemu_args
from monitor import CommandError, Monitor, MonitorError
from screen_stream import ScreenStream


# NIL Display's nested provider reports SDL keycodes. The printable keys
# use the unshifted US layout. Arrows are SDL scancodes with bit 30 set.
_TYPING_KEYS = {
    **{ord(c): c for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    8: "backspace", 9: "tab", 13: "ret", 32: "spc",
    ord("`"): "grave_accent", ord("-"): "minus", ord("="): "equal",
    ord("["): "bracket_left", ord("]"): "bracket_right", ord("\\"): "backslash",
    ord(";"): "semicolon", ord("'"): "apostrophe", ord(","): "comma",
    ord("."): "dot", ord("/"): "slash",
    (1 << 30) | 79: "right", (1 << 30) | 80: "left",
    (1 << 30) | 81: "down", (1 << 30) | 82: "up",
}

# USB keyboard page positions, independent of the host's active layout.
# ANSI backslash and ISO hash share a PC scan code. The extra ISO key
# beside left Shift has a distinct scan code, named "less" by QEMU.
_TYPING_POSITIONS = {
    **dict(enumerate("abcdefghijklmnopqrstuvwxyz1234567890", start=4)),
    40: "ret", 42: "backspace", 43: "tab", 44: "spc",
    45: "minus", 46: "equal", 47: "bracket_left", 48: "bracket_right",
    49: "backslash", 50: "backslash", 51: "semicolon", 52: "apostrophe",
    53: "grave_accent", 54: "comma", 55: "dot", 56: "slash",
    79: "right", 80: "left", 81: "down", 82: "up", 100: "less",
}


# Expand a single committed scalar into one or two US International
# strokes. A dead key followed by Space types the literal punctuation.
_SHIFTED = dict(zip("~!@#$%^&*()_+{}|:\"<>?ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                    "`1234567890-=[]\\;',./abcdefghijklmnopqrstuvwxyz", strict=True))
_COMPOSED = {n: chr(n) for n in range(32, 127)}
for _accent, _bases, _letters in (
    ("'", "aeiouy", "áéíóúý"), ("`", "aeiou", "àèìòù"), ("^", "aeiou", "âêîôû"),
    ("~", "ano", "ãñõ"), ('"', "aeiouy", "äëïöüÿ"),
):
    _COMPOSED[ord(_accent)] = _accent + " "
    for _base, _letter in zip(_bases, _letters, strict=True):
        _COMPOSED[ord(_letter)] = _accent + _base
        _COMPOSED[ord(_letter.upper())] = _accent + _base.upper()


def _key_event(code, down):
    return {"type": "key", "data": {"key": {"type": "qcode", "data": code}, "down": down}}


def _stroke(code, shift, altgr=False):
    events = [_key_event(code, True), _key_event(code, False)]
    if shift:
        events = [_key_event("shift", True), *events, _key_event("shift", False)]
    if altgr:
        events = [_key_event("alt_r", True), *events, _key_event("alt_r", False)]
    return events


def _button_event(button, down):
    return {"type": "btn", "data": {"button": button, "down": down}}


def _relative_events(dx, dy, limit):
    if (type(dx) is not int or type(dy) is not int or not (dx or dy)
            or abs(dx) > limit or abs(dy) > limit):
        raise Refused("Unsupported guest pointer movement.")
    return [
        {"type": "rel", "data": {"axis": "x", "value": dx}},
        {"type": "rel", "data": {"axis": "y", "value": dy}},
    ]


class Refused(ValueError):
    """The host, planner or monitor declined a request."""


class CaptureError(MonitorError):
    """A screen request failed without losing the monitor connection."""


def _unique_fields(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("Ambiguous guest report")
    return row


def _invalid_number(value):
    raise ValueError("Invalid guest number")


class SerialWitness:
    """Drain COM1. Keep only a requested match and fixed, advisory guest reports."""

    _reports = {"boot.ready": "boot", "bootstrap_shell.ready": "shell",
                "desktop_dev.ready": "desktop", "workspace_service.frame_presented": "workspace"}

    def __init__(self, channel, event):
        self.resolved = threading.Event()
        self.matched = False
        self.channel = channel
        self.event = event
        self.report = None
        self.halt = None

    def _observe(self, line):
        try:
            row = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_fields, parse_constant=_invalid_number)
        except (ValueError, RecursionError):
            return
        if (not isinstance(row, dict) or type(row.get("schema")) is not int or row["schema"] != 1
                or not isinstance(row.get("event"), str)):
            return
        name = row["event"]
        if (name in ("kernel.exception", "kernel.exception.nested") and row.get("level") == "fatal"
                and row.get("disposition") == "halted"):
            vector = row.get("vector")
            detail = f" (vector {vector})" if type(vector) is int and 0 <= vector <= 255 else ""
            self.halt = (name, detail)
            self.report = "halted"
        elif name in self._reports and row.get("level") == "info":
            # A generic boot notice cannot replace a more specific milestone.
            if not self.report or name != "boot.ready":
                self.report = self._reports[name]
        # Resolve the initial wait in wire order, even when both messages
        # arrive in one read. An explicit exception probe can observe a halt.
        if not self.resolved.is_set() and (name == self.event or self.halt):
            self.matched = name == self.event
            self.resolved.set()

    def check_halt(self):
        if self.event and self.halt and self.halt[0] != self.event:
            name, detail = self.halt
            raise MonitorError(f"Guest reported {name}{detail} and halted during startup.")

    def watch(self):
        # Discard overlong lines in full, including any JSON-looking suffix.
        try:
            with self.channel.makefile("rb") as stream:
                while line := stream.readline(8192):
                    if not line.endswith(b"\n"):
                        while line and not line.endswith(b"\n"):
                            line = stream.readline(8192)
                        continue
                    if not self.halt and line.startswith(b"{"):
                        self._observe(line)
        except OSError:
            return


class _LiveDrag:
    """One left-button hold on a single guest's synchronous monitor."""

    def __init__(self, session):
        self._session = session
        self._monitor = session.monitor
        self._process = session.process
        self._incarnation = session.incarnation
        self._mouse = None
        self._pressed = False

    def _check_binding(self):
        if (self._session.monitor is not self._monitor or self._session.process is not self._process
                or self._session.incarnation != self._incarnation):
            raise MonitorError("Guest changed during a live drag.")

    def _check_mouse(self, device):
        # Retain each identifier supplied by query-mice, including its presence.
        if (("index" in device and type(device["index"]) is not int)
                or ("name" in device and type(device["name"]) is not str)):
            raise Refused("Invalid guest pointer identity.")
        mouse = device.get("index"), device.get("name")
        if self._mouse is not None and self._mouse != mouse:
            raise Refused("The guest pointer changed during a live drag.")
        self._mouse = mouse

    def move(self, dx, dy, *, guard):
        """Only the first approved, nonzero movement can press the button."""
        try:
            motion = _relative_events(dx, dy, 2 * 127)
            self._session._check_input("guest-live-drag", guard, drag=self)
            if not self._pressed:
                self._monitor.execute("input-send-event", {"events": [_button_event("left", True)]})
                self._pressed = True
                self._check_binding()
            self._monitor.execute("input-send-event", {"events": motion})
        except CommandError as exc:
            self.release()
            raise Refused("QEMU declined the live drag.") from exc
        except MonitorError:
            # Lost synchronization or target. Let the launcher reap the
            # guest without sending another command, even during cleanup.
            if self._session._drag is self:
                self._session._drag = None
            raise
        except Exception:
            # A local refusal or a failed planner still permits cleanup.
            self.release()
            raise

    def release(self):
        """End this drag once, even if its input guard has since expired."""
        if self._session._drag is not self:
            return
        self._session._drag = None
        if not self._pressed:
            return
        self._check_binding()
        try:
            self._monitor.execute("input-send-event", {"events": [_button_event("left", False)]})
        except CommandError as exc:
            raise MonitorError("QEMU declined the live drag release.") from exc


class Session:
    _drag = None
    _variables = None

    def __init__(self, process, planner, witness, scratch, persistent=False, source=None, *, control=None):
        # Separate from the public guest label and changing state revision.
        self.incarnation = secrets.token_hex(16)
        self.process = process
        self.planner = planner
        self.witness = witness
        self.scratch = scratch
        self.persistent = persistent
        self.source = source
        self.monitor = Monitor(control, control) if control is not None else Monitor(process.stdout, process.stdin)
        self.stream_status = "ready" if control is not None else None
        self._viewer = None
        self._renew = False

    def state(self):
        response = self.monitor.execute("query-status")
        if not isinstance(response, dict) or not isinstance(response.get("status"), str):
            raise MonitorError("Missing QEMU state")
        return response["status"]

    def wait_for_event(self, timeout):
        deadline = time.monotonic() + timeout
        while not self.witness.resolved.wait(0.05):
            if self.process.poll() is not None:
                raise MonitorError("Guest exited before reporting readiness")
            if time.monotonic() >= deadline:
                raise MonitorError(f"Timed out waiting for serial event {self.witness.event!r}")
        if not self.witness.matched:
            self.witness.check_halt()

    def settle(self, seconds):
        """Keep checking the guest after an early milestone such as boot.ready."""
        deadline = time.monotonic() + seconds
        while True:
            self.witness.check_halt()
            if self.process.poll() is not None:
                raise MonitorError("Guest exited during startup.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.05, remaining))

    def close_stream(self):
        if self._viewer is not None:
            self._viewer.close()
            self._viewer = None
        if self.stream_status == "stream":
            self.stream_status = "ready"
        self._renew = False

    def _stream_frame(self, guard):
        if self._renew:
            self.close_stream()
        if self._viewer is None:
            self._viewer = ScreenStream(self.monitor.connect_display())
        # Establishing a viewer can take time. Recheck before requesting pixels.
        if not guard("running"):
            raise Refused("Guest changed while opening the display.")
        started = time.monotonic()
        frame = self._viewer.frame(timeout=0.5)
        # QEMU backs off on an idle VGA surface, eventually beyond the
        # input deadline. Renew on the next acknowledged request only.
        self._renew = time.monotonic() - started > 0.175
        self.stream_status = "stream"
        return frame

    def _screen(self, destination, *, stream_guard=None):
        # QEMU only sees our private path. No monitor input is taken from the guest.
        if destination is None:
            raise Refused("Specify --capture FILE.png when opening this session.")
        if stream_guard is not None:
            try:
                frame = self._stream_frame(stream_guard)
            except Refused:
                self.close_stream()
                raise
            except (OSError, ValueError, CommandError):
                self.close_stream()
                self.stream_status = "fallback"
                if not stream_guard("running"):
                    raise Refused("Guest changed during display fallback.") from None
            else:
                self._write_frame(destination, frame)
                return
        source = self.scratch / "frame.png"
        try:
            self.monitor.execute("screendump", {"filename": str(source), "format": "png"})
            if source.stat().st_size > 64 * 1024 * 1024:
                raise CaptureError("Frame exceeds the capture size limit")
            frame = source.read_bytes()
        except CommandError as exc:
            raise CaptureError("QEMU declined the screen capture") from exc
        finally:
            source.unlink(missing_ok=True)
        self._write_frame(destination, frame)

    @staticmethod
    def _write_frame(destination, frame):
        if not frame.startswith(b"\x89PNG\r\n\x1a\n"):
            raise CaptureError("QEMU did not produce a PNG frame")
        # Exclusive creation prevents overwriting a guest disk or an existing capture.
        try:
            with open(destination, "xb") as output:
                output.write(frame)
        except FileExistsError as exc:
            raise Refused("Capture already exists. Choose a new file.") from exc

    def _check_input(self, operation, guard, *, drag=None):
        def check_owner():
            if self._drag is not drag:
                raise Refused("Guest input belongs to a different gesture.")
            if drag is not None:
                drag._check_binding()

        check_owner()
        if not callable(guard) or self.state() != "running":
            raise Refused("Guest input needs an attended running machine.")
        expected = self.planner("transition", "running", operation)
        if expected != {"expected": "running"}:
            raise Refused("The displayed guest is no longer current.")
        check_owner()
        if operation in ("guest-move", "guest-click", "guest-drag", "guest-scroll", "guest-live-drag"):
            # Both supported machine layouts have one relative PS/2 mouse.
            mice = self.monitor.execute("query-mice")
            if (not isinstance(mice, list) or len(mice) != 1 or not isinstance(mice[0], dict)
                    or mice[0].get("current") is not True or mice[0].get("absolute") is not False):
                raise Refused("The guest needs one active relative pointer.")
            if drag is not None:
                drag._check_mouse(mice[0])
                check_owner()
        if self.state() != "running" or guard("running") is not True:
            raise Refused("The displayed guest is no longer current.")
        check_owner()

    def tap_key(self, key, *, guard):
        """Send one navigation key from the attended desk. QEMU handles release."""
        codes = {"up": "up", "down": "down", "left": "left", "right": "right",
                 "esc": "esc", "enter": "ret"}
        if type(key) is not str or key not in codes:
            raise Refused("Choose a guest key from the local display.")
        try:
            self._check_input("guest-key", guard)
            self.monitor.execute("send-key", {
                "keys": [{"type": "qcode", "data": codes[key]}], "hold-time": 50,
            })
        except CommandError as exc:
            raise Refused("QEMU declined the guest key.") from exc

    def type_key(self, keycode, shift, *, guard):
        """Type a logical SDL key using the US key map."""
        self._type_checked(keycode, shift, guard, physical=False)

    def type_position(self, position, shift, *, guard):
        """Send a keyboard position for the guest's own layout to interpret."""
        self._type_checked(position, shift, guard, physical=True)

    def type_altgr(self, position, shift, *, guard):
        """Pair right Alt with one printable position, never a standalone modifier."""
        self._type_checked(position, shift, guard, physical=True, altgr=True)

    def type_composed(self, codepoint, *, guard):
        """Keep the dead key and its completion in the same guarded request."""
        if type(codepoint) is not int or codepoint not in _COMPOSED:
            raise Refused("Unsupported guest character.")
        events = []
        for char in _COMPOSED[codepoint]:
            code = _TYPING_KEYS[ord(_SHIFTED.get(char, char))]
            events.extend(_stroke(code, char in _SHIFTED))
        self._send_typing(events, guard)

    def _type_checked(self, key, shift, guard, *, physical, altgr=False):
        """Pair one key and its modifiers with their releases in one QMP call."""
        keys = _TYPING_POSITIONS if physical else _TYPING_KEYS
        if type(key) is not int or key not in keys or type(shift) is not bool:
            raise Refused("Unsupported guest typing key.")
        # Exclude navigation, editing and whitespace even if ordinary typing
        # accepts them. Right Alt can act as a shortcut in some guest layouts.
        if altgr and (not physical or not (4 <= key <= 39 or 45 <= key <= 56 or key == 100)):
            raise Refused("AltGr needs a printable guest key position.")
        self._send_typing(_stroke(keys[key], shift, altgr), guard)

    def _send_typing(self, events, guard):
        try:
            self._check_input("guest-type", guard)
            self.monitor.execute("input-send-event", {"events": events})
        except CommandError as exc:
            raise Refused("QEMU declined the typed key.") from exc

    def move_pointer(self, dx, dy, *, guard):
        """Send one relative stroke. Positive Y moves toward the bottom edge."""
        # Leave room in the PS/2 queue. A single sync of 1000 counts
        # delivered just five 127-count packets on the hosted layouts.
        events = _relative_events(dx, dy, 500)
        try:
            self._check_input("guest-move", guard)
            self.monitor.execute("input-send-event", {"events": events})
        except CommandError as exc:
            raise Refused("QEMU declined the pointer movement.") from exc

    def click_pointer(self, button, *, guard):
        """Complete one local click without exposing a held button to the caller."""
        if type(button) is not str or button not in ("left", "right"):
            raise Refused("Unsupported guest pointer button.")
        self._button_gesture(button, None, guard)

    def drag_pointer(self, dx, dy, *, guard):
        """Complete a single local left-button drag after the operator lets go."""
        # With four-byte IntelliMouse packets a slow guest received only
        # four packets per burst. Reserve one each for press and release.
        self._button_gesture("left", _relative_events(dx, dy, 2 * 127), guard)

    def begin_drag(self, dx, dy, *, guard):
        """Start one live drag. The attended desk owns its release deadline."""
        if self._drag is not None:
            raise Refused("A live drag is already active.")
        drag = _LiveDrag(self)
        self._drag = drag
        drag.move(dx, dy, guard=guard)
        return drag

    def _button_gesture(self, button, motion, guard):
        def send(down):
            self.monitor.execute("input-send-event", {"events": [_button_event(button, down)]})

        try:
            self._check_input("guest-click" if motion is None else "guest-drag", guard)
            send(True)
        except CommandError as exc:
            raise Refused("QEMU declined the pointer press.") from exc
        # PS/2 sees only the final button state at each input sync. Finish
        # this one-shot gesture without waiting on another frame or plan.
        synchronized = True
        try:
            if motion is not None:
                self.monitor.execute("input-send-event", {"events": motion})
        except CommandError as exc:
            raise Refused("QEMU declined the drag movement.") from exc
        except MonitorError:
            # A lost reply means we must tear down this guest. Further
            # writes on an unsynchronized monitor could target stale state.
            synchronized = False
            raise
        finally:
            if synchronized:
                try:
                    send(False)
                except CommandError as exc:
                    raise MonitorError("QEMU declined the pointer release.") from exc

    def scroll_pointer(self, direction, *, guard):
        """Send exactly one vertical wheel notch to a wheel-aware guest."""
        if type(direction) is not str or direction not in ("up", "down"):
            raise Refused("Unsupported guest scroll direction.")
        button = "wheel-" + direction
        try:
            self._check_input("guest-scroll", guard)
            # PS/2 accumulates wheel deltas on press. Pair the release
            # in the same sync so no held wheel state reaches the next event.
            self.monitor.execute("input-send-event", {"events": [
                _button_event(button, True), _button_event(button, False),
            ]})
        except CommandError as exc:
            raise Refused("QEMU declined the wheel notch.") from exc

    def powerdown(self, *, guard=None):
        """Signal the guest's ACPI power button. Only process exit confirms a stop."""
        if not self.persistent or self.state() != "running":
            raise Refused("Guest shutdown needs a running saved machine.")
        expected = self.planner("transition", "running", "shutdown")["expected"]
        if (expected != "stopped" or self.state() != "running"
                or (guard is not None and not guard("running"))):
            raise Refused("The reviewed shutdown request is no longer current.")
        self.monitor.execute("system_powerdown")

    def act(self, action, capture=None, *, guard=None, stream=False):
        before = self.state()
        if stream and (action != "screen" or guard is None or before != "running"
                       or self.stream_status not in ("ready", "stream")):
            raise Refused("A stream needs an active local guest viewer.")
        expected = self.planner("transition", before, action)["expected"]
        # The child starts paused. Setup, the first frame and approval can
        # take time after the image was handed to QEMU.
        if action == "start":
            if self._variables is not None:
                self._variables.prepare_start()
            if self.source is not None:
                check_source(self.source)
        # Planning may wait on a subprocess. Recheck the displayed target
        # and authorization deadline here, immediately before sending QMP.
        if guard is not None and not guard(before):
            raise Refused("The reviewed request is no longer current.")
        # Closed dispatch remains local even if a planner returns a bad operation.
        if action in ("start", "pause", "resume"):
            if action == "start" and self._variables is not None:
                # A lost reply cannot prove that the guest never ran.
                self._variables.keep = True
            self.monitor.execute({"start": "cont", "pause": "stop", "resume": "cont"}[action])
        elif action == "screen":
            self._screen(capture, stream_guard=guard if stream else None)
        elif action == "shutdown":
            self.monitor.execute("quit")
            if self.process.wait(timeout=5) != 0:
                raise MonitorError("QEMU returned a failure on exit")
        elif action != "status":
            raise Refused("Unknown guest action")
        observed = "stopped" if action == "shutdown" else self.state()
        if observed != expected:
            if action == "screen":
                raise CaptureError("Guest state changed during screen capture")
            raise MonitorError(f"After {action}, expected {expected}, observed {observed}")
        return observed


_OVMF = Path("/usr/share/OVMF")


def _ovmf_files(stack):
    """Open the fixed host pair. Never interpret a firmware path from a request."""
    def image(name):
        fd = os.open(_OVMF / name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        stream = stack.enter_context(os.fdopen(fd, "rb"))
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not info.st_size or info.st_size % 4096:
            raise Refused("Expected a regular, page-aligned OVMF image.")
        return stream, info.st_size

    try:
        code, size = image("OVMF_CODE_4M.fd")
        template, length = image("OVMF_VARS_4M.fd")
    except OSError as exc:
        raise Refused("Install the x86-64 OVMF 4 MiB firmware and variable template in /usr/share/OVMF.") from exc
    if size + length != 4 * 1024**2 or length >= size:
        raise Refused("The OVMF code and variable template do not form a 4 MiB pair.")
    return code, template, length


def has_ovmf():
    try:
        with ExitStack() as files:
            _ovmf_files(files)
            return True
    except Refused:
        return False


def inspect_variables(media):
    if isinstance(media, Machine):
        with ExitStack() as files:
            _, _, length = _ovmf_files(files)
            check_variables(media, length)


def _guest_firmware(stack, scratch, firmware, media, cdrom=None):
    source = cdrom or media
    if firmware not in ("bios", "uefi") or firmware not in source.boot_modes:
        raise Refused("The selected firmware does not match the boot medium.")
    if firmware == "bios":
        return [], (), None
    # The installer determines the firmware. The target machine owns
    # the store. Never give QEMU the factory template or a directory.
    code, template, length = _ovmf_files(stack)
    with template:
        data = template.read(length + 1)
    if len(data) != length:
        raise Refused("The OVMF variable template changed during launch.")
    store = None
    if media.persistent:
        store = stack.enter_context(saved_variables(media, data))
        fd = store.fd
    else:
        variables = stack.enter_context(tempfile.TemporaryFile(dir=scratch))
        variables.write(data)
        variables.flush()
        fd = variables.fileno()
    return [
        "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file=/proc/self/fd/{code.fileno()}",
        "-drive", f"if=pflash,unit=1,format=raw,file=/proc/self/fd/{fd}",
    ], (code.fileno(), fd), store


def _file_limit(media):
    if not media.persistent:
        return 2 * 1024**3
    # RLIMIT_FSIZE applies to each file, including the private PNG capture.
    # The raw block device has a fixed length even for very small guests.
    capacity = media.size + (QCOW_METADATA_BYTES if media.kind == "qcow2" else 0)
    soft, _ = resource.getrlimit(resource.RLIMIT_FSIZE)
    if soft != resource.RLIM_INFINITY and soft < capacity:
        raise Refused("The host file size limit is too low for this saved disk.")
    return max(64 * 1024**2, capacity)


def _prepare_child(parent, limit):
    # Called before exec in the single-threaded launcher, before starting the
    # serial reader. A forcibly killed launcher must not leave a runaway VM.
    # Respect a smaller inherited soft limit and keep core dumps out of the workspace.
    soft, _ = resource.getrlimit(resource.RLIMIT_FSIZE)
    if soft != resource.RLIM_INFINITY:
        limit = min(soft, limit)
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
        os._exit(125)


def _reap(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    if process.stdout is not None:
        process.stdout.close()
    if process.stdin is not None:
        process.stdin.close()


def _clipboard_port(channels, scratch, env, owner, limit):
    # Keep clipboard text, the display connection and GTK's event loop
    # out of the controller, assistant, QMP and serial witness.
    # A background Wayland client cannot rely on owning keyboard focus.
    # Use the same desktop's X11/XWayland selection, never a guessed display.
    if not env.get("DISPLAY"):
        raise Refused("Clipboard sharing needs X11 or XWayland. Turn it off for a Wayland-only session.")
    local, remote = socket.socketpair()
    channels.enter_context(remote)
    with local:
        helper = subprocess.Popen(
            [sys.executable, "-I", "-B", Path(__file__).with_name("clipboard.py"), str(local.fileno())],
            cwd=scratch, env=dict(env, GDK_BACKEND="x11"), start_new_session=True, pass_fds=(local.fileno(),),
            preexec_fn=lambda: _prepare_child(owner, limit), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        channels.callback(_reap, helper)
        if not select.select([helper.stdout], [], [], 5)[0] or helper.stdout.read(6) != b"ready\n":
            raise Refused("Clipboard sharing needs a local display and Python GTK 3 bindings.")
        helper.stdout.close()
    return remote


@contextmanager
def launch(executable, media, plan, planner, window=False, event=None, cdrom=None, *, stream=False):
    if type(stream) is not bool or (stream and window):
        raise Refused("Choose either the local stream or the separate console.")
    share = plan.get("clipboard", False)
    if type(share) is not bool or (share and not window):
        raise Refused("Clipboard sharing requires a separate guest window.")
    mode = plan.get("firmware", "bios")
    args = qemu_args(media, plan["profile"], plan["memory_mib"], plan["cpus"],
                     plan["accelerator"], window, cdrom, firmware=mode,
                     gpu=plan.get("gpu", False), relative=plan.get("relative", False))
    limit = _file_limit(media)
    # These are inherited private channels, never network endpoints.
    parent, child = socket.socketpair()
    with parent, child, ExitStack() as channels, tempfile.TemporaryDirectory(prefix="fission-") as scratch:
        args += ["-S", "-chardev", f"socket,id=guest,fd={child.fileno()}", "-serial", "chardev:guest"]
        control = None
        if stream:
            control, monitor_peer = socket.socketpair()
            channels.enter_context(control)
            channels.enter_context(monitor_peer)
            args += ["-vnc", "none", "-chardev", f"socket,id=control,fd={monitor_peer.fileno()}",
                     "-mon", "chardev=control,mode=control"]
        else:
            args += ["-qmp", "stdio"]
        env = {"PATH": os.defpath, "TMPDIR": scratch, "HOME": scratch, "LC_ALL": "C"}
        if window:
            # GTK otherwise tries to spawn a session bus, which is forbidden
            # by the same QEMU sandbox used in headless mode.
            env.update(GSETTINGS_BACKEND="memory", GIO_USE_VFS="local",
                       DBUS_SESSION_BUS_ADDRESS="disabled:", NO_AT_BRIDGE="1")
            for key in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XAUTHORITY"):
                if key in os.environ:
                    env[key] = os.environ[key]
            env.setdefault("XAUTHORITY", str(Path.home() / ".Xauthority"))
        owner = os.getpid()
        port = _clipboard_port(channels, scratch, env, owner, limit) if share else None
        firmware, flash_fds, store = _guest_firmware(channels, scratch, mode, media, cdrom)
        args += firmware
        pass_fds = (media.fd, child.fileno(), *flash_fds)
        if port is not None:
            args += ["-device", "virtio-serial-pci,id=fission-serial",
                     "-chardev", f"socket,id=clipboard,fd={port.fileno()}", "-device",
                     "virtserialport,bus=fission-serial.0,chardev=clipboard,name=com.redhat.spice.0"]
            pass_fds += (port.fileno(),)
        if stream:
            pass_fds += (monitor_peer.fileno(),)
        if cdrom is not None:
            pass_fds += (cdrom.fd,)
        process = subprocess.Popen(
            [executable, *args], cwd=scratch, env=env, start_new_session=True,
            preexec_fn=lambda: _prepare_child(owner, limit), pass_fds=pass_fds,
            stdin=subprocess.DEVNULL if stream else subprocess.PIPE,
            stdout=subprocess.DEVNULL if stream else subprocess.PIPE, bufsize=0,
        )
        child.close()
        if port is not None:
            port.close()
        if stream:
            monitor_peer.close()
        witness = SerialWitness(parent, event)
        thread = threading.Thread(target=witness.watch, daemon=True)
        try:
            thread.start()
            session = Session(process, planner, witness, Path(scratch), media.persistent,
                              source=cdrom if media.persistent else media, control=control)
            session._variables = store
            session.tablet = window and not plan.get("relative", False)
            channels.callback(session.close_stream)
            session.monitor.handshake()
            if stream:
                display = session.monitor.execute("query-vnc")
                if not isinstance(display, dict) or display.get("enabled") is not False:
                    raise MonitorError("Could not verify that the display listener is disabled.")
            kvm = session.monitor.execute("query-kvm")
            if kvm.get("enabled") is not (plan["accelerator"] == "kvm"):
                raise MonitorError("QEMU did not activate the selected accelerator")
            yield session
        finally:
            _reap(process)
            if thread.is_alive():
                thread.join(timeout=1)
            if media.persistent:
                os.fsync(media.fd)
