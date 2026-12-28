# 0020 · Inspect a guest screen from the local desk

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

A guest started without a GTK console has no visible screen. Checking
its boot progress should not require a restart or a persistent export.

## Decision

Offer **View screen** only when the nested NIL Display provider supports
a private image slot. The person at the desk can request one still while
the guest runs or is paused. Each refresh requires another local action.
The existing Ny planner checks the screen operation. The host checks the
display, guest identity, generation and state before publishing.

Route a QEMU PNG through a private directory shared only with the local
display process. Pass an inherited directory descriptor to the provider.
Keep image bytes and paths out of the panel, requests, receipts, history
and model input. Clear the publication on return, capture failure, state
change or exit. Repaint without the image if the display refuses it.

Keep the current Dimension declaration and assistant permissions. A
preview is a local display operation like viewing the GTK console.
The request pipe and model cannot open it. Refuse proposals while the
preview is visible, including incomplete lines and input already waiting
when the desk reopens. On Linux, sample the unread byte count at that
boundary and reject that prefix on ordinary bounded reads. This keeps
the operator responsive even if the caller stops reading receipts.
Keep power and approval controls on the desk.
The guest receives no keyboard or pointer events from this view.

## Tradeoffs

The image may already be out of date. The operator must refresh it or
use the separate GTK console for interaction. The Linux account and
display process remain trusted. Older providers retain the ordinary
control window without the preview action.

## Verification

Boot a disposable BIOS guest on a private X server without GTK. Check
actual colors, refresh, keyboard and pointer navigation, pause and
return. Verify rejected pipe requests, stale frames, loss of attendance,
capture failures and scratch cleanup. Repeat with an offline Anomalous
image and check that the original disk stays unchanged.
