# 0025 · Scroll inside the guest trackpad

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

A guest list may extend beyond the visible screen. Moving the PS/2
cursor and clicking a scrollbar requires several separate gestures.
A wheel can also generate a burst of events while the guest changes
underneath the pointer. Replaying them later can scroll a different list.

## Decision

Keep the [trackpad](0024-guest-trackpad.md) opt-in. Accept vertical wheel
input over the active pad and offer separate **Up** and **Down** controls
for people without a wheel. Keep all three gestures away from the
control that opens the trackpad. Use the event's own position, age and
direction. Filter horizontal input, modified wheel events and events
that overlap a held button. Cancel an unfinished stroke or click when
the wheel interrupts it.

Require NIL Display's `pointer_modifiers` capability for physical wheel
input. A provider that reads the current keyboard state can miss a
modifier released later in the same batch. Keep the on-screen controls
on displays with pointer timing alone. Require a single held button
from the start of a click or drag.

One gesture requests one notch. Ignore magnitude and spend the current
control revision on dispatch. A fresh confirmed image must arrive
before another gesture can be sent. Never replay or defer a burst.
Keep the existing focus, frame, caller, guest and deadline checks.
Only the local operator can request a direction. The provider verifies
a running machine and relative mouse. It sends a wheel press and its
release together in a single QEMU command.
The assistant, package declaration, history and request pipe gain no
new actions.

## Tradeoffs

A fast wheel can outrun the viewer. The step limit favors predictable
input at the current refresh rate. Guests must enable a wheel-capable
mouse protocol and handle the events themselves. A QEMU acknowledgement
alone cannot confirm that a page moved. Sending Page Up or Page Down
as a fallback would change keyboard behavior in many applications.

## Verification

On private X11, read the selection and independent up and down counters
from a wheel-aware BIOS guest. Compare a wheel turn with each on-screen
control. Check bursts, overlap with a stroke, input outside the pad,
focus loss, old revisions and request refusals. Verify both QEMU
machine layouts with temporary disks and compare hashes after shutdown.
Queue a modifier press, wheel event and modifier release together.
Verify that the old provider supports the buttons alone.
