# 0028 · Adjust a drag while watching the guest

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

[Drag once](0027-guest-drag.md) commits on release. The operator cannot
correct a drop after seeing the effect of guest mouse acceleration.
Keeping the left button down between captures introduces a new failure
mode if the viewer loses focus, stops painting or exits.

## Decision

Offer **Live drag** inside Drag once. A tap does nothing. The first
nonzero movement starts a host-owned drag on the current relative mouse.
Reuse the displayed-frame budget and expiry of Live move, and the
quarter-scale displacement of Drag once. Recheck each movement. Keep the
capability private to this session and out of assistant requests and
history. Disallow overlapping guest input.

Release at the last delivered position without waiting for the next
frame or replaying queued motion. Retire the handle on interruption,
viewer exit, loss of authority or a 15-second limit. Release requires
no new movement approval. If the monitor loses synchronization or
cannot confirm release, tear down the session. Never send a release
to a replacement guest.

## Tradeoffs

Motion follows preview cadence. Quick strokes can finish before the
first update, and a refused move after a press may look like a click.
Stopping cannot undo a delivered change. The time limit bounds a lost
release even when frames keep arriving. A slow host or guest can delay
processing. A QEMU acknowledgment cannot prove the guest consumed input.

## Verification

Observe the button state and displacement in a PS/2 guest during a
reversal and after interruptions. Check stale input, a stalled viewer,
expiry, monitor failure and guest replacement. Move a card in a private
Lambda guest and verify the original disk after exit.
