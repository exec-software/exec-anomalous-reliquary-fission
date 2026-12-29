# 0029 · Let the guest interpret physical key positions

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

[Type in guest](0023-guest-typing.md) maps host symbols through a US
keyboard table. On a German keyboard, for example, the key in the US Y
position reports Z. Passing that symbol through a second German layout
in the guest can produce Y. Other keys have no US symbol at all.

## Decision

Keep the existing typing mode as the default. Offer **Physical keys**
inside it on displays reporting physical keyboard positions. Selecting
this mode requires a focused local click, a new control revision and a
new confirmed image. Reset the key sequence. A missed switch or a key
that arrives during the switch stops typing. Reconnecting always starts
in standard mode.

Read an individual hardware position from the display event. The host
maps a closed set of keyboard usages to QEMU keys and reuses the guarded
guest typing operation with paired press and release. Never guess a
position from a character. Keep Escape local and suppress repeats and
host shortcut chords. Keep both representations out of history, panels,
model input, receipts and the assistant pipe.

## Tradeoffs

The guest chooses its layout. The same key can produce different text
in a BIOS menu and a running desktop. This mode neither configures the
guest nor implements input methods, clipboard transfer or AltGr chords.
Older display builds keep standard typing.

## Verification

Change only a private display's keyboard layout. Compare guest BIOS
readback for the same physical keys in both modes. Exercise Shift,
interruptions, stale frames, unsupported positions and denied requests.
Check a real Anomalous guest and confirm the original image after exit.
