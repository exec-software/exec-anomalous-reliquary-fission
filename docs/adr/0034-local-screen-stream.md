# 0034 · Stream a guest screen to the local operator

Proposed for the hosted Linux desk on 2026-12-28.

## Problem

Watching a boot or moving a pointer currently requires a full QMP
screendump to a private file for every frame. The desktop waits another
250 ms after displaying it. The viewer needs a more direct source of
pixels while keeping the operator's input, the assistant request pipe
and the VM lifecycle separate.

## Decision

Offer a local stream as an explicit guest display choice. Keep ordinary
stills and the separate GTK console unchanged. Use QEMU's disabled
listener configuration and an inherited Unix socket pair for the
monitor. On the first acknowledged automatic refresh, send one endpoint
of a new socket pair to that QEMU with QMP. No host address, listening
socket, external client or display credential is involved.

Read just the raw framebuffer and size changes. One displayed frame
authorizes scheduling at most one next frame. The host checks the same
person, guest incarnation, generation, state and deadlines used for
stills. Keep the existing private NIL Display image slot, input guards
and receipt boundary. Freeze disconnects the pixel channel. Back also
retires the image. A lost or malformed monitor ends the session.

## Tradeoffs

Full frames cost memory bandwidth and still require PNG encoding at
the NIL Display boundary. They avoid carrying dirty rectangles across a
resize or guest change. QEMU backs off on a static display, so renew a
slow channel before input freshness expires. Fall back to the existing
refresh path on a bounded pixel failure and show the change locally.

## Verification

Check framing, timeouts, resize, malformed rectangles, single-use
descriptor transfer, stale frames and cleanup. Verify the lack of a
listener on a real sandboxed QEMU. Compare a ticking BIOS guest's
pixels with the native window on an isolated X server. Freeze and
restart the stream and verify that the request pipe cannot see the
screen or control the viewer. Check ordinary capture and input modes
again on a relocated package.
