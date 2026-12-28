# 0021 · Watch a running guest from the local desk

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

An operator checking a long boot currently has to request every still.
A free-running screenshot loop would keep capturing even when the display
falls behind or goes away. If every frame also invalidated the controls,
a press and release could straddle a refresh and lose the click.

## Decision

Keep the [single still](0020-guest-preview.md) as the default. While
viewing a running guest, the operator can turn on **Auto refresh** or
**Freeze** the last frame. The host retains the exact person, guest
incarnation and generation for the watch. Recheck that binding and the
observed running state for each capture. Keep the assistant and guest
input boundaries of the original preview.

Use the existing private image slot. The panel carries a separate frame
number. Change the control revision for a mode change, and keep it stable
as automatic frames arrive. Only after the Ny window has submitted the
matching image can its acknowledgement schedule one more capture. Wait
at least 250 milliseconds from that acknowledgement. A slow display
reduces the rate. Each publication starts a three-second deadline
for display confirmation and the next capture. There is no frame
backlog or catch-up loop.

Stop on return, suspension, a stale subject, display timeout or failed
capture. The operator must opt in again to restart. Keep the prior frame
on an explicit Freeze. A change in observed VM state clears the preview.

## Tradeoffs

This is for watching progress. QEMU still encodes PNGs, the host still
checks each operation with the planner, and the renderer decodes every
new frame. The refresh rate is bounded and depends on that work. A
full-rate interactive console still needs a different display transport
and explicit guest input routing. A display acknowledgement records a
successful submission and cannot establish a person's identity.

## Verification

Use a disposable VGA guest and private X server. Compare actual changing
pixels with the published frames. Hold a click across a refresh, freeze
and restart, leave during capture and check that publication stops.
Refuse proposals, stale or repeated acknowledgements, a changed binding
and a stalled display. Verify no automatic capture for a paused guest.
Boot an offline Anomalous image through Lambda and verify its checksum.
