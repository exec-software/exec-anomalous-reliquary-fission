# 0019 · Open the reviewed overview from Lambda Reactor

Accepted for the hosted Linux desktop on 2026-12-28.

[0041](0041-catalogue-library.md) adds a library picker and updates
the menu refresh guidance for newer Lambda desktops.

## Problem

The unpacked desktop entry opens an image directly and expects Fission
on the executable search path. A user who wants to start at the reviewed
catalogue must type a terminal command. Lambda's nested Linux desktop can
already discover and activate graphical applications through GIO.

## Decision

Offer one optional, per-user **Fission Guest Overview** entry with its
own desktop ID. Use absolute paths for the packaged launcher, catalogue
and icon. Invoke a fixed operation with no image, model, request pipe or
shell. Preserve the ordinary launcher and all file associations.

Require a valid reviewed installation before pinning. Bind activation to
the absolute locations, package fingerprint, Dimension revision and
digest, and the identities of the store, lock and snapshot. Check the
entry before and after the native inventory lookup. A removal while that
worker runs must cancel activation. Reuse the existing
overview, setup and provider checks. A changed or withdrawn registration
requires a fresh pin. Removing the entry blocks future launches through it
and leaves the registration and running guests alone.

Publish without replacement. Remove only the expected user-owned entry
for that build location and catalogue, including after withdrawal. Never
rewrite a conflicting entry or edit the system application directories.

## Tradeoffs

The operator must keep the unpacked build at its installed location.
The Linux account, launcher and desktop remain trusted. The binding
identifies a previously reviewed selection. It cannot authenticate a
publisher, a person or an assistant. Lambda lists applications at startup,
so the operator must reopen the nested desktop to refresh Reactor.
The direct Anomalous guest still needs its own installation path.

## Verification

Use disposable XDG directories, a relocated build and a private display.
Validate the desktop entry and use Lambda's real application watcher to
discover it, open the correct two cards and cancel before boot. Test
withdrawal, reinstallation, changed package files, stale menu tokens,
edited entries, competing files and paths with spaces. Confirm no real
menu, association or running desktop changes.
