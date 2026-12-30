# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

"""Run with python3 -I -B tests/compose_xkb.py. No display or VM is opened."""

from contextlib import ExitStack
from ctypes import CDLL, c_char_p, c_int, c_size_t, c_uint32, c_void_p, create_string_buffer
from pathlib import Path
import sys
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from provider import Session, _COMPOSED


# Map QEMU's PC key names to XKB evdev positions independently of Fission.
KEYS = {
    **dict(zip("1234567890", range(10, 20))),
    **dict(zip("qwertyuiop", range(24, 34))),
    **dict(zip("asdfghjkl", range(38, 47))),
    **dict(zip("zxcvbnm", range(52, 59))),
    "minus": 20, "equal": 21, "bracket_left": 34, "bracket_right": 35,
    "semicolon": 47, "apostrophe": 48, "grave_accent": 49, "shift": 50,
    "backslash": 51, "comma": 59, "dot": 60, "slash": 61, "spc": 65,
}
NO_DEFAULT_INCLUDES, NO_ENVIRONMENT_NAMES = 1, 2
NOTHING, COMPOSING, COMPOSED, CANCELLED = range(4)


def keyboard(stack):
    lib = CDLL("libxkbcommon.so.0")

    def bind(name, result, *args):
        function = getattr(lib, "xkb_" + name)
        function.restype, function.argtypes = result, args
        return function

    def own(kind, pointer):
        if not pointer:
            raise RuntimeError(f"libxkbcommon could not create {kind} for us(intl) / en_US.UTF-8")
        stack.callback(bind(kind + "_unref", None, c_void_p), pointer)
        return pointer

    # Ignore the operator's XKB environment, custom includes and ~/.XCompose.
    flags = NO_DEFAULT_INCLUDES | NO_ENVIRONMENT_NAMES
    context = own("context", bind("context_new", c_void_p, c_int)(flags))
    include = bind("context_include_path_append", c_int, c_void_p, c_char_p)
    if not include(context, b"/usr/share/X11/xkb"):
        raise RuntimeError("Missing system XKB data at /usr/share/X11/xkb")
    names = (c_char_p * 5)(b"evdev", b"pc105", b"us", b"intl", b"")
    keymap_new = bind("keymap_new_from_names", c_void_p, c_void_p, c_void_p, c_int)
    keymap = own("keymap", keymap_new(context, names, 0))
    state = own("state", bind("state_new", c_void_p, c_void_p)(keymap))
    data = Path("/usr/share/X11/locale/en_US.UTF-8/Compose").read_bytes()
    table_new = bind("compose_table_new_from_buffer", c_void_p, c_void_p, c_char_p, c_size_t,
                     c_char_p, c_int, c_int)
    table = own("compose_table", table_new(context, data, len(data), b"en_US.UTF-8", 1, 0))
    compose = own("compose_state", bind("compose_state_new", c_void_p, c_void_p, c_int)(table, 0))

    symbol = bind("state_key_get_one_sym", c_uint32, c_void_p, c_uint32)
    update = bind("state_update_key", c_int, c_void_p, c_uint32, c_int)
    direct = bind("keysym_to_utf32", c_uint32, c_uint32)
    feed = bind("compose_state_feed", c_int, c_void_p, c_uint32)
    status = bind("compose_state_get_status", c_int, c_void_p)
    text = bind("compose_state_get_utf8", c_int, c_void_p, c_char_p, c_size_t)
    reset = bind("compose_state_reset", None, c_void_p)

    def replay(events):
        held = set()
        output = ""
        statuses = []
        for event in events:
            data = event["data"]
            if event["type"] != "key" or data["key"]["type"] != "qcode":
                raise RuntimeError(f"Expected a QEMU key event, got {event!r}")
            name, down = data["key"]["data"], data["down"]
            if type(down) is not bool or (name in held) == down:
                raise RuntimeError(f"Unbalanced key event {event!r}")
            key = KEYS[name]
            if down:
                held.add(name)
                sym = symbol(state, key)
                if feed(compose, sym):  # XKB ignores Shift for Compose.
                    phase = status(compose)
                    statuses.append(phase)
                    if phase == NOTHING:
                        output += chr(direct(sym))
                    elif phase == COMPOSED:
                        buf = create_string_buffer(5)
                        if not 1 <= text(compose, buf, len(buf)) <= 4:
                            raise RuntimeError("Expected one UTF-8 scalar from Compose")
                        output += buf.value.decode()
                        reset(compose)
                    elif phase == CANCELLED:
                        raise RuntimeError("Compose cancelled the input sequence")
            else:
                held.remove(name)
            update(state, key, down)
        if held:
            raise RuntimeError(f"Keys still held after dispatch: {held}")
        return output, statuses

    return replay


def main():
    accents = "áéíóúýàèìòùâêîôûãñõäëïöüÿ"
    supported = "".join(map(chr, range(32, 127))) + accents + accents.upper()
    difference = set(map(ord, supported)) ^ set(_COMPOSED)
    if difference:
        raise RuntimeError(f"Unexpected change to the 145-character repertoire: {sorted(difference)}")
    guest = Session.__new__(Session)
    guest.monitor = Mock()
    guest.state = Mock(return_value="running")
    guest.planner = Mock(return_value={"expected": "running"})
    with ExitStack() as stack:
        replay = keyboard(stack)
        for char in supported:
            guest.monitor.reset_mock()
            guest.type_composed(ord(char), guard=lambda state: state == "running")
            guest.monitor.execute.assert_called_once()
            command, payload = guest.monitor.execute.call_args.args
            if command != "input-send-event" or set(payload) != {"events"}:
                raise RuntimeError(f"Unexpected QMP command for {char!r}: {command}, {payload}")
            expected = [COMPOSING, COMPOSED] if char in "'\"`^~" or not char.isascii() else [NOTHING]
            try:
                actual = replay(payload["events"])
            except (RuntimeError, KeyError) as exc:
                raise RuntimeError(f"Could not replay {char!r} from {payload}: {exc}") from exc
            if actual != (char, expected):
                raise RuntimeError(f"Expected {char!r} with states {expected}, got {actual} from {payload}")
    print(f"us(intl) and en_US.UTF-8 Compose verified all {len(supported)} guest characters.")


if __name__ == "__main__":
    main()
