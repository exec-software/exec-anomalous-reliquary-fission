# 0035 · Type composed characters into a US International guest

Accepted for the hosted Linux desktop on 2026-12-29.

## Problem

Physical keys preserve key positions, but the host and guest can have
different keyboard layouts. Sending both a host dead key and its later
composed result would type the accent twice. Some hosts also deliver
intermediate edits and several characters in one commit.

## Decision

Offer **US Intl** as a separate choice after the operator clicks
**Type in guest**. It requires a display that reports committed text,
key timing and focus. Reset unfinished host composition when entering
the mode. Require a fresh displayed frame after switching.
While selected, only a single printable character committed during a
fresh local key press may request guest typing. Discard intermediate
edits, repeats and shortcut chords. Keep Escape local. Stop on an
unsupported character, an ambiguous commit or loss of focus.

The host maps the character to a fixed US International key sequence.
A supported accented letter uses a dead key followed by a letter.
A literal dead-key symbol uses that key followed by Space. Send all
presses and releases in one guarded guest typing operation. Never
accept a caller-specified key sequence. Keep the existing checks on
the guest, person, mode, frame, deadline and operation sequence.
There is no text buffer, clipboard, history entry or assistant action.

[NIL Display #16](https://github.com/exec-software/exec-nilf-display/pull/16)
provides the optional text events and reset operation. Subscribe with
`text_commits`, then check `reset_text_input` at selection. A click
alone left a pending accent attached to the first letter after
switching back. The display resets the local input context without
changing the host layout.

## Tradeoffs

This mode assumes a guest configured for US International with dead
keys. A plain US guest sees the individual keystrokes. A guest may
interpret a sequence differently. A successful monitor response
confirms delivery to QEMU only. The mode covers printable ASCII and
a bounded set of Latin letters. Standard typing remains available for
editing and navigation. A commit outside the initiating key press is
ignored. This excludes some asynchronous input methods.

## Verification

Compare the mapping with the installed XKB US International layout.
Inspect guest keyboard output through independent TCG and KVM boots.
Use a private X display to exercise real dead keys, focus changes,
mode switching, a held key, cancellation and request isolation.
Test refusal of malformed and replayed messages. Check a relocated
build with the updated provider and a provider without text support.
