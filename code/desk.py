# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Serialized Linux owner of one display, one request pipe and one QEMU child."""

from array import array
from contextlib import ExitStack, closing, nullcontext
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import termios
import time

from admission import NAVIGATION_KEYS, authorize
from history import recording
from machine import after_install
from monitor import MonitorClosed, MonitorError
from provider import CaptureError, Refused, launch


REVIEW_MS = 30_000
WATCH_INTERVAL_MS = 250
STREAM_INTERVAL_MS = 30
MOTION_REFRESH_MS = 60
WATCH_TIMEOUT_MS = 3_000
INPUT_FRAME_MS = 1_000
DRAG_LIMIT_MS = 15_000
STREAMING = ("live", "pull")
POINTER_VIEWS = ("trackpad", "drag", *STREAMING)
TYPING_VIEWS = ("typing", "physical", "altgr", "compose")
_TYPING_SWITCHES = {
    ("typing", b"compose"): "compose",
    ("compose", b"standard"): "typing",
    ("typing", b"physical"): "physical",
    ("physical", b"altgr"): "altgr",
    ("altgr", b"plain"): "physical",
}
_LAYOUT_BUTTONS = tuple(button for _, button in _TYPING_SWITCHES)
_PRESS_PREFIX = rb"([1-9][0-9]{0,17}) ([1-9][0-9]{0,17}) "
_PRESS = re.compile(_PRESS_PREFIX + rb"([1-9][0-9]{0,9}) ([01])")
_GLYPH = re.compile(_PRESS_PREFIX + rb"([1-9][0-9]{0,6})")
INPUT_VIEWS = ("keys", *TYPING_VIEWS, *POINTER_VIEWS)
AUTOMATIC = ("watch", *INPUT_VIEWS)
# These four proposals are also available to the local classifier. Only
# the explicit request pipe can propose one of the fixed navigation keys.
PROPOSALS = ("status", "pause", "resume", "shutdown")
_DELTA = rb"(0|-?[1-9][0-9]{0,2}) (0|-?[1-9][0-9]{0,2})"
_MOTION = re.compile(_DELTA + rb" ([1-9][0-9]{0,17}) ([1-9][0-9]{0,17})")
# Small classifiers can overlook a negation or collapse a sequence. Decline
# common examples up front. This is a usability check, never authorization.
AMBIGUOUS = re.compile(rb"\b(?:no|not|never|dont|cannot|cancel|except|and|then|unless|instead|if)\b|n't\b", re.I)


def now_ms():
    return time.monotonic_ns() // 1_000_000


@dataclass(frozen=True)
class Review:
    action: str
    subject: tuple
    expires: int
    force: bool = False


class _ObservationClosed(MonitorError):
    """The guest disconnected during a status read or a display capture."""


class Desk:
    def __init__(self, guest, worker, requests, emit, attended, connected, model=None, recorder=None,
                 registration=None, preview_dir=None):
        if requests and model is not None:
            raise Refused("Choose one source of assistant requests.")
        self.guest = guest
        self.stream = getattr(guest, "stream_status", None) == "ready"
        self.tablet = getattr(guest, "tablet", False) is True
        self.saved = getattr(guest, "persistent", False) is True
        self.worker = worker
        self.receipt = emit
        self.attended = attended
        self.connected = connected
        self.pipe = "open" if requests else "off"
        self.model = model
        self.registration = registration
        self.withdrawn = False
        self.thinking = None
        self.operator = f"uid.{os.getuid()}"
        self.agent = ("local." if model is not None else "pipe.") + secrets.token_hex(8)
        self.session = secrets.token_hex(16)
        self.recorder = recorder
        self.history_failed = False
        self.target = recorder.history.guest if recorder else secrets.token_hex(5).upper()
        self.generation = 1
        self.revision = 1
        self.review = None
        self.power_requested = False
        self.notice = "-"
        self.state = "prelaunch"
        self.view = "desk"
        self.preview = preview_dir / "preview.png" if preview_dir is not None else None
        self.captures = 0
        self.captured = "-"
        self.image_owner = None
        self.watch_due = None
        self.watch_until = 0
        self.frame_started = 0
        self.input_frame = None
        self.previous_live_frame = None
        self.input_after = 0
        self.input_notice = "-"
        self.drag_handle = None
        self.drag_until = 0
        self.key_sequence = 0
        self.typing_stopped = False
        self.exit_revision = None

    def subject(self, actor):
        principal = self.operator if actor == "person" else self.agent
        return (principal, actor, actor + "." + self.session, self.target, self.generation,
                self.guest.incarnation)

    def proposal(self, action, actor, *, force=False):
        return Review(action, self.subject(actor), now_ms() + REVIEW_MS, force)

    def emit(self, event, **fields):
        try:
            self.receipt(event, **fields)
        except (BrokenPipeError, BlockingIOError):
            self.pipe = "closed"

    def record(self, event, proposal=None):
        if self.recorder is None:
            return True
        if self.history_failed:
            return False
        try:
            if proposal is not None:
                self.recorder.review(proposal.subject[4], proposal.action)
            else:
                self.recorder.event(event)
            return True
        except (OSError, ValueError):
            self.history_failed = True
            self.revision += 1
            print("Assistant history unavailable. Further requests disabled.", file=sys.stderr)
            return False

    def check_registration(self, *, full=True):
        if self.withdrawn:
            return False
        if self.registration is None or self.registration.current(full=full):
            return True
        # Reinstalling the same build must never reconnect a previous session.
        # Leave any operator power confirmation intact.
        self.withdrawn = True
        if self.view in TYPING_VIEWS:
            self.stop_typing(failed=True)
        elif self.view in POINTER_VIEWS:
            self.change_input_controls()
            self.view = "watch"
        elif self.thinking or (self.review and self.review.subject[1] == "agent"):
            self.cancel("-")
        else:
            self.revision += 1
        return False

    def offer(self, action):
        if not self.check_registration():
            if self.model is None:
                self.emit("denied")
            return
        proposal = self.proposal(action, "agent")
        if not self.record("review", proposal):
            if self.model is None:
                self.emit("denied")
            return
        self.review = proposal
        self.revision += 1

    def dispatch(self, proposal):
        # The exact child, current machine state and attended display must
        # survive the round trip through Dimension. There is no action queue.
        actor = proposal.subject[1]
        if proposal.force and (actor != "person" or proposal.action != "shutdown" or not self.saved):
            return False
        key = NAVIGATION_KEYS.get(proposal.action)
        if key and (actor != "agent" or self.model is not None or self.pipe != "open"
                    or self.view != "desk" or self.state != "running"):
            return False

        registration = self.registration if actor == "agent" else None

        def resolve():
            if actor == "agent" and not self.check_registration():
                return None
            if self.guest.process.poll() is not None or self.guest.state() != self.state:
                return None
            if actor == "agent" and self.model is None and (
                    self.pipe != "open" or not self.connected()):
                return None
            if not self.attended():
                return None
            return self.subject(actor)

        def guard(before):
            # The provider calls this after planning, immediately before QMP.
            # Reacquire the SDK lock, then recheck the package and live guest.
            if registration is not None:
                try:
                    held.enter_context(registration.dispatch_lock())
                except (OSError, ValueError):
                    self.check_registration()
                    return False
            return (before == self.state and resolve() == proposal.subject
                    and now_ms() < proposal.expires)

        action = proposal.action
        try:
            options = {}
            if actor == "agent" and self.recorder is not None:
                options["on_receipt"] = lambda tag: self.record("receipt " + tag)
            with ExitStack() as admission:
                command = self.worker
                if registration is not None:
                    command, options["pass_fds"] = admission.enter_context(registration.admission(command))
                approved = authorize(command, action, proposal.subject, resolve, proposal.expires, **options)
        except MonitorError:
            raise
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
            if registration is not None:
                self.check_registration()
            print(f"Fission admission unavailable: {exc}", file=sys.stderr)
            return False
        if not approved:
            return False
        try:
            with ExitStack() as held:
                if key:
                    self.guest.tap_key(key, guard=guard)
                elif action == "shutdown" and self.saved and not proposal.force:
                    self.guest.powerdown(guard=guard)
                    # ACPI is asynchronous. Even a much later exit may be
                    # the result of the operator's request to close the VM.
                    self.power_requested = True
                else:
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
        if self.view != "desk" or self.pipe != "open" or self.review is not None or self.history_failed:
            self.emit("denied")
            return
        action = line.decode("ascii", errors="replace")
        if action in NAVIGATION_KEYS:
            if self.state != "running":
                self.emit("denied")
                return
        elif action not in PROPOSALS or (self.saved and self.state != "running" and action == "shutdown"):
            self.emit("denied")
            return
        self.offer(action)

    def ask(self, prompt):
        # Only a deliberate submission from the operator's window can start
        # inference. Neither the snapshot nor private identifiers go with it.
        if (self.view != "desk" or self.history_failed or self.model is None or self.review or self.thinking
                or self.state not in ("paused", "running") or not self.check_registration()):
            return
        self.revision += 1
        self.notice = "-"
        if (not re.fullmatch(rb"[ -~]{1,96}", prompt) or not prompt.strip()
                or AMBIGUOUS.search(prompt)):
            self.notice = "Ask for one action in a short, direct sentence."
            return
        try:
            self.model.start(prompt)
        except (ValueError, OSError, RuntimeError):
            self.notice = "Unable to submit this request."
            return
        # Never propose destruction based on a guess about an ambiguous "stop".
        may_discard = bool(re.search(rb"\b(?:shutdown|shut down|power off|discard|end (?:the |this )?session)\b",
                                     prompt, re.I))
        self.thinking = (self.subject("agent"), may_discard)

    def poll_model(self):
        if not self.thinking:
            return
        action = self.model.poll()
        if action is None:
            return
        owner, may_discard = self.thinking
        self.thinking = None
        self.revision += 1
        if owner != self.subject("agent") or self.guest.state() != self.state:
            self.notice = "Guest changed. Ask again."
        elif action == "reject" or (action == "shutdown" and not may_discard):
            self.notice = "Try asking for one guest action."
        elif self.saved and action == "shutdown" and self.state != "running":
            self.notice = "Resume the guest before requesting shutdown."
        elif action not in PROPOSALS:
            self.notice = "No usable response from the local model."
        else:
            # A label opens a review. It can never issue an approval.
            self.offer(action)

    def cancel(self, notice, decision="cancelled"):
        if self.thinking:
            self.model.cancel()
            self.thinking = None
        if self.review and self.review.subject[1] == "agent":
            self.record(decision)
            if self.model is None and self.pipe == "open":
                self.emit("denied")
        self.review = None
        self.revision += 1
        self.notice = notice

    def observe(self):
        # Check the small inventory once per poll. Also measure the package
        # while a model result or an operator decision is outstanding.
        self.check_registration(full=bool(self.thinking or self.review))
        # The optional separate GTK console can also change machine state.
        # Invalidate any displayed request before publishing a fresh reading.
        try:
            state = self.guest.state()
        except MonitorClosed as exc:
            raise _ObservationClosed(str(exc)) from exc
        if state != self.state:
            self.hide_screen()
            self.cancel("Guest state changed. Previous requests expired.")
            self.generation += 1
            self.state = state
            if not self.dispatch(self.proposal("status", "person")):
                raise Refused("Unable to confirm the new guest state.")

    def release_drag(self):
        handle, self.drag_handle = self.drag_handle, None
        if handle is not None and self.guest.process.poll() is None:
            handle.release()

    def finish_drag(self, notice):
        self.change_input_controls()
        self.input_after = self.captures
        self.input_notice = notice
        self.view = "trackpad"

    def hide_screen(self):
        self.release_drag()
        if self.stream:
            self.guest.close_stream()
        if self.preview is not None:
            self.preview.unlink(missing_ok=True)
        self.image_owner = None
        self.input_frame = None
        self.previous_live_frame = None
        self.typing_stopped = False
        self.exit_revision = None
        self.watch_due = None
        self.view = "desk"

    def watch_current(self):
        return (self.state == "running" and self.image_owner == self.subject("person")
                and self.attended() and self.guest.process.poll() is None)

    def poll_watch(self):
        if self.view not in AUTOMATIC:
            return
        now = now_ms()
        if now >= self.watch_until or not self.watch_current():
            self.hide_screen()
            self.revision += 1
        elif self.drag_handle is not None and now >= self.drag_until:
            self.finish_drag("Drag ended")
        elif self.watch_due is not None and now >= self.watch_due:
            self.watch_due = None
            self.show_screen()

    def show_screen(self):
        # This is the local operator's display, outside assistant dispatch.
        if (self.preview is None or self.review or self.thinking
                or self.state not in ("running", "paused") or not self.attended()):
            return
        mode = self.view
        automatic = mode in AUTOMATIC
        owner = self.image_owner if automatic else self.subject("person")
        expires = self.watch_until if automatic else now_ms() + REVIEW_MS

        def current(before):
            return (before == self.state and self.guest.process.poll() is None
                    and self.guest.state() == before and self.subject("person") == owner
                    and self.attended() and now_ms() < expires)

        # Frame numbers advance independently. Keep a held Freeze or Back
        # click valid across automatic updates to the same guest.
        if not automatic:
            self.revision += 1
        self.view = "unavailable"
        staging = self.preview.with_suffix(".tmp")
        try:
            started = now_ms()
            transport = {}
            if automatic and self.stream and self.guest.stream_status != "fallback":
                transport["stream"] = True
            state = self.guest.act("screen", staging, guard=current, **transport)
            if not current(state) or staging.stat().st_size > 16 * 1024 * 1024:
                return
            staging.chmod(0o600)
            staging.replace(self.preview)
            self.captures += 1
            self.frame_started = started
            self.captured = time.strftime("%H:%M:%S")
            self.image_owner = owner
            self.view = mode if automatic else "preview"
            if automatic:
                self.watch_until = now_ms() + WATCH_TIMEOUT_MS
        except CaptureError:
            pass
        except MonitorError as exc:
            self.drag_handle = None  # Unusable monitor. The session must end.
            if isinstance(exc, MonitorClosed):
                raise _ObservationClosed(str(exc)) from exc
            raise
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
            # Failed planning and refused captures leave a usable desk.
            pass
        finally:
            staging.unlink(missing_ok=True)
            if self.view == "unavailable":
                self.release_drag()
                if self.stream:
                    self.guest.close_stream()
                self.preview.unlink(missing_ok=True)
                self.image_owner = None
                self.input_frame = None
                if automatic:
                    self.revision += 1

    def change_input_controls(self):
        self.release_drag()
        # A tap or mode switch can be followed by an exit in the same
        # display read. The outgoing controls may still dismiss the row.
        self.exit_revision = self.revision
        self.revision += 1
        self.input_frame = None
        self.previous_live_frame = None
        self.key_sequence = 0
        self.typing_stopped = False

    def stop_typing(self, *, failed=False):
        self.change_input_controls()
        self.typing_stopped = failed
        self.view = "watch"

    def switch_typing(self, button):
        # Never reinterpret the rest of a word after an expired mode click.
        verb, _, frame = button.partition(b" ")
        target = _TYPING_SWITCHES.get((self.view, verb))
        if (target is None or self.input_frame is None or self.input_frame[0] != self.revision
                or frame != str(self.input_frame[1]).encode() or now_ms() >= self.input_frame[2]):
            self.stop_typing(failed=True)
            return
        self.change_input_controls()
        self.view = target
        self.input_after = self.captures
        self.input_notice = "-"

    def type_press(self, button):
        # The display emits one numbered press or one committed scalar.
        # Losing a character must also block a trailing Enter in that batch.
        mode = self.view
        verb, _, args = button.partition(b" ")
        # One sequence spans ordinary keys and AltGr combinations. The
        # window cannot request a modifier outside an individual stroke.
        send = None
        if mode == "typing" and verb == b"press":
            send = self.guest.type_key
        elif mode in ("physical", "altgr") and verb == b"position":
            send = self.guest.type_position
        elif mode == "altgr" and verb == b"level3":
            send = self.guest.type_altgr
        elif mode == "compose" and verb == b"glyph":
            send = self.guest.type_composed
        match = (_GLYPH if mode == "compose" else _PRESS).fullmatch(args)
        if send is None or not match or self.input_frame is None:
            self.stop_typing(failed=True)
            return
        revision, number, deadline = self.input_frame
        if (self.revision != revision or int(match[1]) != self.key_sequence + 1
                or int(match[2]) != number):
            self.stop_typing(failed=True)
            return
        self.key_sequence += 1
        owner = self.image_owner

        def current(before):
            return (before == "running" and self.view == mode and self.revision == revision
                    and self.image_owner == owner and self.watch_current()
                    and self.preview.is_file() and now_ms() < min(deadline, self.watch_until))

        if not current("running"):
            self.stop_typing(failed=True)
            return
        try:
            if mode == "compose":
                send(int(match[3]), guard=current)
            else:
                send(int(match[3]), match[4] == b"1", guard=current)
        except MonitorError:
            raise
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
            self.stop_typing(failed=True)

    def live_motion(self, button):
        """Use a displayed frame once. A newer image cannot renew an older sample."""
        mode = self.view
        dragging = mode == "pull"
        verb, _, args = button.partition(b" ")
        match = _MOTION.fullmatch(args)
        if verb != (b"carry" if dragging else b"slide") or not match or self.input_frame is None:
            return False
        dx, dy, source, frame = map(int, match.groups())
        revision, number, deadline = self.input_frame
        limit_x, limit_y = (229, 161) if dragging else (457, 322)
        if (self.revision != revision or frame != number or number <= self.input_after
                or not (dx or dy) or abs(dx) > limit_x or abs(dy) > limit_y):
            return False
        if source != frame:
            # Keep just the last local position while this frame is spent.
            # Only the immediately following frame can carry the correction.
            previous = self.previous_live_frame
            if previous is None or previous[:2] != (revision, source) or source + 1 != frame:
                return False
            deadline = min(deadline, previous[2])
        self.input_after = number
        owner = self.image_owner
        if dragging:
            if self.drag_handle is None:
                self.drag_until = now_ms() + DRAG_LIMIT_MS
            deadline = min(deadline, self.drag_until)

        def current(before):
            return (before == "running" and self.view == mode and self.revision == revision
                    and self.image_owner == owner and self.watch_current() and self.preview.is_file()
                    and now_ms() < min(deadline, self.watch_until))

        if not current("running"):
            return False
        try:
            if not dragging:
                self.guest.move_pointer(dx, dy, guard=current)
            elif self.drag_handle is None:
                self.drag_handle = self.guest.begin_drag(dx, dy, guard=current)
            else:
                self.drag_handle.move(dx, dy, guard=current)
        except MonitorError:
            self.drag_handle = None
            raise
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
            return False
        self.input_notice = "Dragging" if dragging else "Sent movement"
        # Advance an already scheduled capture, never start another one
        # while waiting for a submitted image.
        if self.watch_due is not None:
            self.watch_due = min(self.watch_due, now_ms() + MOTION_REFRESH_MS)
        return True

    def gesture_action(self, gesture):
        """Select only the actions offered by the current row."""
        if self.view == "keys":
            match = re.fullmatch(rb"tap (up|down|left|right|esc|enter)", gesture)
            if not match:
                return
            key = match[1].decode("ascii")
            return self.guest.tap_key, (key,), "Sent " + key.capitalize()
        if self.view == "trackpad" and gesture in (b"click left", b"click right"):
            side = gesture[6:].decode("ascii")
            return self.guest.click_pointer, (side,), "Sent " + side + " click"
        if self.view == "trackpad" and gesture in (b"scroll up", b"scroll down"):
            direction = gesture[7:].decode("ascii")
            return self.guest.scroll_pointer, (direction,), "Sent scroll " + direction
        if self.view in ("trackpad", "drag"):
            dragging = self.view == "drag"
            match = re.fullmatch((rb"drop " if dragging else rb"move ") + _DELTA, gesture)
            if not match:
                return
            dx, dy = int(match[1]), int(match[2])
            if not (dx or dy):
                return
            # A drag uses quarter scale. Leave room in the PS/2 queue
            # for both button edges, even with four-byte mouse packets.
            if dragging and abs(dx) <= 229 and abs(dy) <= 161:
                return self.guest.drag_pointer, (dx, dy), "Sent drag"
            if not dragging and abs(dx) <= 457 and abs(dy) <= 322:
                return self.guest.move_pointer, (dx, dy), "Sent movement"

    def viewer_gesture(self, button):
        """Consume one displayed revision for one menu tap or trackpad gesture."""
        mode = self.view
        gesture, _, frame = button.rpartition(b" ")
        action = None
        if self.input_frame is not None:
            revision, number, deadline = self.input_frame
            if revision == self.revision and frame == str(number).encode():
                action = self.gesture_action(gesture)
        if action is None and mode != "drag":
            return
        # One gesture spends this revision before any potentially slow work.
        # Disable the row until a subsequent capture reaches the window.
        self.change_input_controls()
        self.input_after = self.captures
        # Even an expired or malformed drop spends the one-use mode.
        if mode == "drag":
            self.view = "trackpad"
            self.input_notice = "Drag not confirmed"
            if action is None:
                return
        else:
            self.input_notice = "Key not sent" if mode == "keys" else "Mouse input refused"
        dispatch, args, notice = action
        expected_view = self.view
        owner = self.image_owner

        def current(before):
            return (before == "running" and self.view == expected_view and self.revision == revision + 1
                    and self.image_owner == owner and self.watch_current()
                    and self.preview.is_file() and now_ms() < min(deadline, self.watch_until))

        if not current("running"):
            return
        try:
            dispatch(*args, guard=current)
        except MonitorError:
            raise
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
            return
        self.input_notice = notice

    def selects_controls(self, button):
        if self.tablet and button == b"trackpad":
            return False
        if self.view == "watch":
            return button in (b"keys", b"typing", b"trackpad")
        if button == b"trackpad":
            return self.view in ("live", "drag", "pull")
        if self.input_frame is None or now_ms() >= self.input_frame[2]:
            return False
        return ((self.view == "trackpad" and button in (b"live", b"drag"))
                or (self.view == "drag" and button == b"pull"))

    def screen_input(self, button):
        if button == b"back":
            self.hide_screen()
            self.revision += 1
        elif self.view in AUTOMATIC:
            if now_ms() >= self.watch_until or not self.watch_current():
                self.hide_screen()
                self.revision += 1
            elif button == b"done" and (self.view == "keys" or self.view in POINTER_VIEWS):
                self.change_input_controls()
                self.view = "watch"
            elif self.drag_handle is not None and now_ms() >= self.drag_until:
                self.finish_drag("Drag ended")
            elif self.selects_controls(button):
                self.view = button.decode("ascii")
                self.change_input_controls()
                self.input_after = self.captures
                self.input_notice = "-"
            elif self.view == "drag" and button == b"pull":
                # The window has already selected Live drag. If its frame
                # expired in transit, retire both sides of that selection.
                self.finish_drag("Drag not confirmed")
            elif self.view in TYPING_VIEWS and button.startswith(_LAYOUT_BUTTONS):
                self.switch_typing(button)
            elif self.view in TYPING_VIEWS and button in (b"done", b"missed"):
                self.stop_typing(failed=button == b"missed")
            elif self.view in TYPING_VIEWS and button.startswith((b"press", b"position", b"level3", b"glyph")):
                self.type_press(button)
            elif self.view == "pull" and button == b"release" and self.drag_handle is not None:
                self.finish_drag("Sent drag")
            elif self.view in STREAMING and button.startswith((b"slide", b"carry")):
                if not self.live_motion(button):
                    self.change_input_controls()
                    self.view = "watch"
            elif self.view == "drag" and button.startswith(b"drop"):
                self.viewer_gesture(button)
            elif self.view in ("keys", "trackpad") and button.startswith((b"tap ", b"click ", b"move ", b"scroll ")):
                self.viewer_gesture(button)
            elif button == b"freeze" and self.view == "watch":
                if self.stream:
                    self.guest.close_stream()
                self.typing_stopped = False
                self.watch_due = None
                self.view = "preview"
                self.revision += 1
            elif button == f"missing {self.captures}".encode():
                self.hide_screen()
                self.view = "unavailable"
                self.revision += 1
            elif button == f"shown {self.captures}".encode():
                # Only the current submitted image can schedule another.
                if self.watch_due is None:
                    fast = self.stream and self.guest.stream_status != "fallback"
                    self.watch_due = now_ms() + (STREAM_INTERVAL_MS if fast else WATCH_INTERVAL_MS)
                if self.view in INPUT_VIEWS and self.captures > self.input_after:
                    # Keep the last displayed frame valid while the next
                    # travels to the window. Repaints never extend its life.
                    if self.view in STREAMING and self.input_frame and self.input_frame[1] != self.captures:
                        self.previous_live_frame = self.input_frame
                    self.input_frame = (self.revision, self.captures, self.frame_started + INPUT_FRAME_MS)
            elif self.view == "pull" and not button.startswith((b"shown ", b"missing ")):
                self.change_input_controls()
                self.view = "watch"
        elif button == b"refresh":
            self.show_screen()
        elif button == b"watch" and self.view == "preview" and self.watch_current():
            self.view = "watch"
            self.watch_until = now_ms() + WATCH_TIMEOUT_MS
            self.revision += 1

    def input(self, line):
        if not line and self.view == "pull":
            self.screen_input(b"done")
            return
        if not line and self.view in TYPING_VIEWS:
            self.stop_typing(failed=True)
            return
        revision, _, button = line.partition(b" ")
        if revision != str(self.revision).encode("ascii"):
            if (self.view in AUTOMATIC and button in (b"back", b"done", b"missed")
                    and self.exit_revision == self.revision - 1
                    and revision == str(self.exit_revision).encode("ascii")):
                self.screen_input(button)
            return
        if self.view != "desk":
            self.screen_input(button)
            return
        if button == b"preview":
            self.show_screen()
            return
        if (button == b"force" and self.saved and self.review and not self.review.force
                and self.review.subject[1] == "person" and self.review.action == "shutdown"):
            # Escalation is an independent operator proposal with a fresh frame.
            self.cancel("-")
            self.review = self.proposal("shutdown", "person", force=True)
            return
        if button == b"end":
            self.cancel("-")
            self.review = self.proposal("shutdown", "person", force=self.saved and self.state == "paused")
            return
        if button.startswith(b"ask "):
            self.ask(button[4:])
            return
        if self.thinking:
            if button == b"deny":
                self.cancel("Request cancelled.")
            return
        if self.review:
            if self.review.subject[1] == "agent" and not self.check_registration():
                return
            if button == b"deny":
                self.cancel("Request denied." if self.review.subject[1] == "agent" else "Cancelled.", "denied")
                return
            if button != b"allow":
                return
            decision = self.review
            # A rapid second click must not authorize the next request.
            remaining = decision.expires - now_ms()
            if remaining <= 0:
                self.cancel("Request expired.", "expired")
                return
            if remaining > REVIEW_MS - 450:
                return
            self.review = None
        elif ((button == b"pause" and self.state == "running") or
              (button == b"resume" and self.state == "paused")):
            decision = self.proposal(button.decode("ascii"), "person")
        else:
            return

        self.revision += 1
        agent = decision.subject[1] == "agent"
        allowed = (not agent or self.record("allowed")) and self.dispatch(decision)
        self.notice = "Action declined or expired."
        if allowed and decision.action in NAVIGATION_KEYS:
            self.notice = "Sent " + NAVIGATION_KEYS[decision.action].capitalize() + " to the guest."
        elif allowed:
            self.notice = {"pause": "Guest paused.", "resume": "Guest resumed.",
                           "status": "Guest status shared once.", "shutdown": "-"}[decision.action]
        requested = self.saved and decision.action == "shutdown" and not decision.force
        if agent:
            outcome = "requested" if requested else "completed"
            self.record(outcome if allowed else "blocked")
        if allowed and requested:
            self.notice = "Power request sent. Waiting for the guest to shut down."
        if self.model is not None and allowed and decision.action == "status":
            self.notice = "The guest is " + self.state + "."
        if decision.subject[1] == "agent" and self.model is None:
            if not allowed:
                self.emit("denied")
            elif requested:
                self.emit("requested", action="shutdown")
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
            if self.review.force:
                review = "force"
        channel = self.pipe
        if self.model is not None:
            channel = "busy" if self.thinking else "local"
        notice = self.notice
        if self.withdrawn:
            channel = "withdrawn"
        if self.history_failed:
            channel = "off"
            notice = "History unavailable. Assistant disabled."
        if self.view in INPUT_VIEWS:
            pending = self.captures <= self.input_after
            if self.view in STREAMING and self.input_frame is not None:
                pending = False
            notice = "pending" if pending else self.input_notice
        elif self.view == "watch" and self.typing_stopped:
            notice = "typing-stopped"
        fields = (self.revision, plan["profile"], plan["memory_mib"], plan["cpus"],
                  plan["accelerator"], self.state, review, seconds, notice, channel,
                  self.target, self.generation, "saved" if self.saved else "temporary", self.view,
                  self.captured if self.image_owner else "-", self.captures)
        # This advisory label changes no controls, target or review revision.
        report = getattr(getattr(self.guest, "witness", None), "report", None)
        if report not in ("boot", "shell", "desktop", "workspace", "halted"):
            report = None
        if self.stream or self.tablet or report:
            fields += (self.guest.stream_status if self.stream else "tablet" if self.tablet else "-",)
        if report:
            fields += (report,)
        return "|".join(map(str, fields))


class Lines:
    """Bound a pipe read, including unterminated lines and discarded suffixes."""

    def __init__(self, stream, limit=64):
        self.fd = stream.fileno()
        self.limit = limit
        self.buffer = bytearray()
        self.discard = False
        self.rejected = 0

    def reject_pending(self):
        # A proposal can coincide with Back, or be waiting for space in
        # the receipt pipe. Mark just the queued bytes without blocking
        # the UI on either pipe. A partial line stays invalid through LF.
        if self.buffer:
            self.buffer.clear()
            self.discard = True
        queued = array("i", [0])
        fcntl.ioctl(self.fd, termios.FIONREAD, queued)
        self.rejected = queued[0]

    def read(self):
        chunk = os.read(self.fd, min(self.rejected, 256) if self.rejected else 256)
        if not chunk:
            return None
        if self.rejected:
            self.rejected -= len(chunk)
            self.discard = not chunk.endswith(b"\n")
            return [b""] if b"\n" in chunk else []
        self.buffer.extend(chunk)
        lines = []
        while b"\n" in self.buffer:
            line, _, self.buffer = self.buffer.partition(b"\n")
            lines.append(b"" if self.discard or len(line) > self.limit else bytes(line))
            self.discard = False
        if len(self.buffer) > self.limit:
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


def _guest_exit(desk, result):
    pending = desk.review is not None
    if pending:
        desk.cancel("Guest exited.")
    if result:
        raise MonitorError("The guest process failed.")
    # A forced stop leaves the loop with state "stopped" instead.
    if not pending and not desk.power_requested and desk.state == "running" and desk.attended():
        return True


def control(desk, display, path, plan):
    try:
        return _control_loop(desk, display, path, plan)
    except _ObservationClosed as exc:
        # QEMU can close QMP before poll() sees its exit. Never issue a
        # second command or infer success from a lost action reply.
        desk.drag_handle = None
        try:
            result = desk.guest.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            raise MonitorError("Lost the guest display connection while QEMU was still running.") from exc
        return _guest_exit(desk, result)
    except MonitorError:
        # Never attempt more QMP writes after losing synchronization.
        desk.drag_handle = None
        raise
    finally:
        desk.release_drag()


def _control_loop(desk, display, path, plan):
    ui = Lines(display.stdout, limit=128)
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
    viewing = False
    next_poll = now_ms() + 1000
    while desk.state != "stopped":
        result = desk.guest.process.poll()
        if result is not None:
            return _guest_exit(desk, result)
        if caller and (desk.pipe != "open" or not desk.connected()):
            desk.pipe = "closed"
            caller = None
            if desk.review and desk.review.subject[1] == "agent":
                desk.cancel("Request cancelled. Input closed.")
        if desk.review and now_ms() >= desk.review.expires:
            desk.cancel("Request expired.", "expired")
        if now_ms() >= next_poll:
            desk.observe()
            next_poll = now_ms() + 1000
        desk.poll_model()
        if caller and viewing and desk.view == "desk":
            caller.reject_pending()
        viewing = desk.view != "desk"
        frame = desk.snapshot(plan)
        if frame != previous:
            publish(path, frame)
            previous = frame
        # One proposal at a time. Lack of a receipt reader must never block
        # operator input. PIPE_BUF space suffices for one short receipt.
        inputs = [ui.fd]
        if caller and not desk.review and select.select([], [sys.stdout], [], 0)[1]:
            inputs.append(caller.fd)
        wait = 0.1
        if desk.drag_handle is not None:
            wait = min(wait, max(0, desk.drag_until - now_ms()) / 1000)
        if desk.watch_due is not None:
            wait = min(wait, max(0, desk.watch_due - now_ms()) / 1000)
        ready, _, _ = select.select(inputs, [], [], wait)
        if ui.fd in ready:
            lines = ui.read()
            if lines is None:
                raise RuntimeError("The Lambda display closed unexpectedly.")
            for line in lines:
                desk.input(line)
            # A burst can keep this descriptor readable for several frames.
            # Process exits in the batch before servicing a due capture.
            if desk.view in TYPING_VIEWS or desk.view in STREAMING:
                desk.poll_watch()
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
        # A pending Back or Freeze gets priority over the capture timer.
        desk.poll_watch()


def run_desk(commands, scratch, args, executable, media, plan, planner, emit, dark=False, cdrom=None,
             registration=None, *, review_install=False):
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        raise Refused("The desktop needs a graphical display. Use run for a headless guest.")
    if args.requests and not request_pipe():
        raise Refused("Use --requests only with an anonymous input pipe on standard input.")
    assistant = nullcontext()
    if args.assistant is not None:
        from local_model import LocalModel
        assistant = closing(LocalModel(args.assistant))
    source = "pipe" if args.requests else "local" if args.assistant is not None else None
    with assistant as model, recording(getattr(args, "record", None), source) as recorder:
        command, worker = commands
        path = scratch / "panel"
        command = [*command, path]
        if dark:
            command.append("--dark")
        with launch(executable, media, plan, planner, args.window, cdrom=cdrom,
                    stream=getattr(args, "stream", False)) as guest:
            exited = supervise(command, guest, worker, model, args.requests, emit, path, plan, recorder,
                               registration if model is not None else None)
            if (exited is True and review_install and media.persistent and cdrom is not None
                    and source is None and registration is None and recorder is None):
                # The writable flash descriptor belongs to this launch.
                # Validate it before leaving the provider's context.
                if (plan.get("firmware", "bios") == "uefi") != (guest._variables is not None):
                    raise Refused("The guest firmware changed. Reopen the saved machine.")
                return after_install(media, guest._variables)


def supervise(command, guest, worker, model, requests, emit, path, plan, recorder=None, registration=None):
    # The launch request authorizes startup only after the initial frame.
    preview_dir = path.parent / "screen"
    preview_dir.mkdir(mode=0o700)
    desk = Desk(guest, worker, requests, emit,
                lambda: display.poll() is None, channel_open, model, recorder, registration, preview_dir)
    publish(path, desk.snapshot(plan))
    directory = os.open(preview_dir, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        env = dict(os.environ, SDL_APP_NAME="Fission", ND_PREVIEW_DIR_FD=str(directory))
        display = subprocess.Popen(command, env=env, pass_fds=(directory,),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0)
    finally:
        os.close(directory)
    try:
        return control(desk, display, path, plan)
    finally:
        if desk.review and desk.review.subject[1] == "agent":
            desk.record("cancelled")
        display.stdout.close()
        if display.poll() is None:
            display.terminate()
            try:
                display.wait(timeout=2)
            except subprocess.TimeoutExpired:
                display.kill()
                display.wait()
        desk.hide_screen()
