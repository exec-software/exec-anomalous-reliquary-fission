# 0030 · Opt in to right Alt on a guest keyboard

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

[Physical keys](0029-physical-keys.md) lets a guest interpret key
positions, but suppresses both Alt keys. On a German keyboard this
prevents typing an at sign with AltGr and Q. The nested display reports
the same right Alt position on a US host. A guest may use this key for
shortcuts. The host cannot infer what a particular combination will do.

## Decision

Require a separate **Enable AltGr** click in Physical keys. Show the
active mode, start a fresh sequence and require a newly displayed frame.
Disabling it returns to Physical keys. Losing focus ends typing.

Observe a fresh right Alt press in the active mode. Check the position
and queued modifiers on each key. Allow only right Alt with a letter,
number or punctuation position, optionally shifted. Ignore Ctrl, left
Alt, Meta, mode-switch and navigation chords. Keep Escape local. Do
not synthesize Ctrl and Alt or infer AltGr from a host symbol.

Group the right Alt press, optional Shift, key and matching releases
in one guarded guest typing operation per character. The VM never
waits for a later local key-up to release its modifiers. Reuse the
private input channel and the guest, frame, focus and replay checks.
Provide no independent modifier, text injection or assistant operation.

## Tradeoffs

The guest chooses the character or shortcut. The option is off on every
new connection. Some host environments intercept a chord or supply a
different modifier combination. Repeated characters need separate
presses. QEMU accepting the packet cannot guarantee guest consumption.

## Verification

Inspect the modifier bits on a private X server with multiple layouts.
Read the guest's raw keyboard bytes for both Shift states on KVM and
TCG. Exercise focus loss, keys held across a mode change, ordinary
typing after release, unsupported chords and denied requests. Check
the same keys in a sample guest that interprets right Alt.
