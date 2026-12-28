# 0027 · Drag with the guest's left button

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

[Live move](0026-live-pointer.md) steers the cursor without touching a
guest button. Moving a window or selecting text requires a press, motion
while pressed and a release. A guest button held across preview frames
could stay down through a lost focus event, stalled renderer or pause.

## Decision

Offer **Drag once** from the local trackpad. Wait for a fresh confirmed
frame, draw a stroke and commit only on primary release inside the pad.
A tap has no effect. Leaving the pad, a second button, scrolling or a
resize cancels the stroke. Escape, Done or focus loss ends the mode.
The window never requests a separate guest press or release.

Consume the control revision for one bounded relative drag from the
guest cursor. Recheck the person, guest, image deadline, running state,
planner and relative mouse. Send the left press, motion and release in
separate QEMU input syncs. Always finish the release after a confirmed
press on a usable monitor. If release cannot be confirmed, end the
session. Return to the ordinary trackpad after a dispatch attempt.
Expose no drag operation to the assistant, history or command pipe.

## Tradeoffs

The guest sees a single displacement after the operator releases.
Acceleration and clipping can affect its destination. This works for
moving objects and selections that accept immediate drags. Use the GTK
console for timed holds, drawing along a path or adjusting a drop while
the guest button is down. A committed gesture can finish after focus
changes. It cannot be recalled.

## Verification

Check QEMU event order and error handling. Read the held state, motion
and button counts in a disposable PS/2 guest. Verify cancellation, stale
frames, rapid repeats, return to ordinary motion and denied assistant
requests. Try moving a card on an offline Lambda desktop. Compare the
source disk hashes after exit.
