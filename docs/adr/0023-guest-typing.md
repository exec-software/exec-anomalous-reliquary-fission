# 0023 · Type in a focused guest viewer

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

The [six menu buttons](0022-guest-keys.md) can select an installer option.
Entering a name or typing at a prompt still requires another window.
Sending all keys whenever a guest is visible would also send Fission
shortcuts and could leave input enabled after switching applications.

## Decision

Offer **Type in guest** during Auto refresh only on a nested display
that reports keyboard focus. A local pointer click requests typing.
Wait for a newly captured image to reach the window. Mark the active
mode on screen. Escape or **Stop typing** returns to read-only watching.
A focus loss ends typing even if focus comes back immediately. A change
of guest or state, suspension, a failed display or Back clears the mode.
Another click is required to start again.

Use NIL Display's focus transitions, key age and repeat flag. Route
ordinary US keys from this window only. Retain Escape, suppress host
shortcut chords and repeats, and never forward paste, a macro, arbitrary
text or an unmatched key release. Keep the six mouse buttons separate.

Give each physical press a sequence number within the current control
revision. The serialized host requires the next number and the most
recently confirmed frame, less than one second old. Recheck the running
guest, private binding, window and deadline after Ny planning. Send one
QEMU input command with both press and release, including any Shift.
Stop typing on an expired or refused press. Never retry a partial input.

Keep typed keys off the public declaration, disk panel, history, request
pipe, model and receipts. Only the private display channel carries key
events. The guest can display or record anything it receives.

## Tradeoffs

The supported layout is limited. The guest interprets the physical key
positions using its own layout and lock state. Frames still arrive at
most four times a second, so the guest can receive multiple presses
before the next image. A slow system may drop out of typing. Focus is
a local window signal. A key sent before focus loss can finish afterward.
On interruption the window suppresses shortcuts until a click or Escape,
so the rest of a word cannot change the guest's power state. General pointer routing
and a full-rate console still need a separate design.

## Verification

Use an isolated X server and a disposable BIOS guest to read back fast
typing, shifted keys and editing keys. Verify loss and regain of focus,
Escape, repeat suppression and refusal of assistant input. Recheck
replays, deadlines, changed guests and provider failure independently.
Type into an Anomalous shell from the relocated build, observe its
response and verify the source disk remains unchanged. Check the
existing menu buttons on an older display provider.
