# 0048 · Share new text with one Linux guest

Accepted for the hosted Linux desktop on 2027-01-01. Extends
[0046](0046-linux-console.md).

## Problem

A guest keyboard can paste text already present inside the guest. It
cannot exchange clipboard contents with the host. The tested QEMU 8.2
GTK build could negotiate a guest agent but had no GTK clipboard peer.
Clipboard text can include secrets. A guest can replace text the person
is about to paste.

## Decision

Offer two-way clipboard sharing only for a separate window, off on every
new launch. Show a warning and the sharing state before Start. Reset the
choice when changing console type or attaching or ejecting an installer.
Never include this choice in machine preferences, snapshots or archives.

Use an inherited socket pair, a single virtio serial port named
`com.redhat.spice.0` and a separate Python GTK process. The peer speaks
only the clipboard subset of the SPICE agent protocol. It requires
clipboard-by-demand and selection support. It advertises new UTF-8
CLIPBOARD copies up to 256 KiB and requests guest text after a grab.
Leave PRIMARY, files, images, mouse commands and display configuration
alone. Keep the current offer in memory. Reject stale asynchronous
responses and coalesce overlapping guest grabs. Clear the peer with
the guest. Add no listener, SPICE server, guest path or agent command.

## Tradeoffs

The host needs GTK 3 Python bindings and X11 or XWayland. A background
helper has no focused Wayland window. The guest needs virtio console
support and an active spice-vdagent desktop session. Sharing is a
session-wide trust decision. It can expose later copies, including
passwords. Clipboard managers on either desktop may retain them.
Invalid framing, a lost channel or an oversized guest message can end
sharing while the VM continues. A fresh launch needs fresh consent.

## Verification

Run the [Linux console checks](../../seed.md#verify-the-linux-console).
Test a fresh Linux boot with sharing off, then opt in on a private
display. Compare new multiline UTF-8 copies in both directions. Confirm
the prior host clipboard and both PRIMARY selections remain private.
Check that no test text reached the CLI transcript or approval history.
