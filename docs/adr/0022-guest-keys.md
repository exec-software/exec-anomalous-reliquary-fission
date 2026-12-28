# 0022 · Navigate a guest menu from the local viewer

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

A watched guest can stop at a boot or installer menu. The operator
previously had to launch with a separate console to make a selection.
Forwarding host keystrokes while the viewer has focus would turn
shortcuts, typed requests and key repeats into guest input.

## Decision

Keep [Auto refresh](0021-guest-watch.md) read-only by default. Offer a
separate **Guest keys** row while it is active. Only a primary mouse
press and release on the same named button can request a single tap.
The six choices are Up, Down, Left, Right, Esc and Enter. The physical
keyboard stays with Fission, including Escape. Done restores ordinary
watching and Back clears the image.

Wait for a new image after entering this mode and after each tap.
Bind a tap to the control revision and the most recent frame the window
confirmed. The displayed frame can still be current as its successor
travels to the window. Give it at most one second from capture start.
Consume the revision before planning. Check the running state, subject,
display and deadline again immediately before sending one fixed QEMU
key with an automatic release. Never queue or retry input.

Keep the operation separate from the command loop, Dimension verbs,
request pipe, history and model. The closed provider table selects the
key code. Ny validates the running state. Neither accepts custom input
sequences or monitor commands.

## Tradeoffs

Even Enter can commit changes to a saved disk. The buttons act on the
running guest, which may change between a frame and the click. A QEMU
acknowledgement says that the emulator accepted the tap. The guest
might ignore it. A slow frame or delayed click can expire. Use the
separate GTK console for text entry and general interaction. The Linux
operator, private display and host remain trusted.

## Verification

In a private X session, count BIOS keyboard events and inspect their
scan codes in VGA pixels. Check all six buttons, cancelled clicks,
physical keyboard isolation, return, pause and requests. Exercise
stale revisions and frames, replay, changed subjects, slow planning,
display loss and QEMU refusal independently. Inspect the packaged
Anomalous guest before and after Enter and verify the disk checksum.
