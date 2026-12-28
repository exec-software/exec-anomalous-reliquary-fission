# 0024 · Move and click a guest mouse from the viewer

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

The existing guest profiles and the Lambda guest use a relative PS/2
mouse. A scaled screenshot cannot tell us where that mouse is. Guest
acceleration, clipping and changes in display size can all move a cursor
away from a guessed position. An installer may act on a single click.

## Decision

Keep the viewer read-only on entry. Offer **Trackpad** during Auto
refresh when NIL Display reports focus transitions and pointer timing.
Require a local click and a new displayed frame before accepting input.
A primary drag in the preview requests one relative move on release.
A stationary press leaves the guest alone. Separate **Left click** and
**Right click** controls act at the guest cursor. Wait for another
displayed frame after each action. Neither button occupies the area
that opens the trackpad. A second click there is harmless even after
a fresh frame. Never capture the host pointer.

Cancel a gesture that leaves its target or crosses a focus, output or
control change. Escape, Done or focus loss ends the mode. A pause,
display failure, suspension or a change of guest also retires input.
Reject stale display events. Keep physical keys local.

Reuse the guest menu's single-use control revision and one-second
frame deadline. Check the running guest, binding, latest acknowledged
image and deadline before dispatch. Keep relative movement bounded,
require a current relative mouse and allow only complete individual
clicks. Send down and up in adjacent QEMU commands. Always attempt
release after a confirmed press. An uncertain release ends the session.
The assistant, command loop and request pipe have no pointer
operation. Never write coordinates to the panel, receipts or history.

## Tradeoffs

Relative motion works with the existing virtual hardware and avoids
adding a tablet driver requirement. The guest can ignore or accelerate
movement. Watch its cursor before clicking. The window shows at most
four frames a second. It cannot provide continuous movement, a held
guest button or drag and drop. An action already dispatched may finish
after focus changes.

## Verification

Read back cursor movement and individual button transitions from an
isolated BIOS guest on both virtual machine profiles. Exercise the
packaged viewer with private X11, including cancelled drags, rapid focus
loss and regain, Escape, fresh frames and denied assistant requests.
Test stale input, changed subjects, QEMU failures and old display
providers separately. Check the original guest image after shutdown.
