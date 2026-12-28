# 0026 · Move the guest cursor during a stroke

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

A [trackpad stroke](0024-guest-trackpad.md) moves the guest cursor
only after release. A guest can accelerate or clip relative movement.
The operator needs to see the result in time to correct the stroke.
Forwarding every motion would queue input behind screen captures.

## Decision

Add **Live move** inside the existing trackpad. Keep ordinary strokes,
clicks and wheel input in the original mode. Require a local click and a
new confirmed frame before live input. While the primary button is held
inside the preview, keep only the latest local position. Round both
positions on the same grid and subtract the starting position and the
distance already sent. A stationary pointer produces no input. Never send a
guest button, wheel event or key from this mode.

Spend each confirmed frame at most once on a bounded relative move.
Keep the control revision stable within the mode so displaying a new
image does not cancel the stroke. Use the host's monotonic deadlines,
the displayed frame and the original guest binding. Recheck the mouse,
guest and operator at dispatch. Let confirmed movement request an
earlier capture. Keep idle refresh at its normal rate.

Release, leaving the pad, a second button, a wheel turn, stale input or
a window change discards unfinished motion. Escape, Done and loss of
focus return to read-only watching. A refused dispatch stops live input.
The assistant, history, catalogue and request pipe receive no motion.

## Tradeoffs

An already delivered movement cannot be undone. A quick stroke may end
before its last sample is sent. The separate trackpad keeps deliberate
movement on release. This mode still uses the private preview slot and
depends on capture, planning and display speed. It does not capture the
host cursor or hold a button inside the guest.

## Verification

On private X11, read several PS/2 positions from a disposable BIOS
guest during one held stroke. Check both guest button counters, direction
changes, hover, release, cancellation, a focus round trip and stale
frames. Exercise the packaged viewer against an offline Lambda guest.
Compare disk hashes after shutdown and check the previous trackpad,
scrolling and keyboard controls.
