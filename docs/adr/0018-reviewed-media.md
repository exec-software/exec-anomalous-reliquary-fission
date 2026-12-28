# 0018 · Retire changed boot media before use

Accepted for the hosted Linux build on 2026-12-28.

## Problem

The Linux picker pins a file descriptor, so changing a path cannot
redirect the pending boot. A writer can still change the open file
during setup. After cancellation the OS may reuse the descriptor number,
even for the same file.

## Decision

Keep the open read-only file object and its original device, inode, length
and modification time in a host-only selection. Check the file around
format inspection and repeat the format and version checks before use.
Close the file on rejection or when its selection ends. A later selection
gets its own file object. Keep paths and descriptors out of assistant
requests, receipts and saved settings.

Check before preparing a clone or blank installation disk and again
before publishing it. Check the disposable input or attached installer
when building the QEMU arguments, and again after planning the first
start while the virtual CPUs are still stopped. Leave writable machine
disks under their existing locks and geometry checks. A blank installer
target needs no boot signature.

## Tradeoffs

These bounded checks avoid hashing a large disk at every step. A rename
or unlink changes the inode change time, so that timestamp cannot serve
as the content version. Touching the modification time requires a fresh
review. A same-size payload edit with the original modification time and
unchanged headers can escape detection. The host still requires trusted,
offline inputs. It cannot prevent a concurrent write after the last
check, revoke a running guest's file access, or authenticate a person.

## Verification

Exercise same-size writes, changed headers with restored timestamps,
descriptor reuse, pathname replacement, and edits during staging. Check
that failed creation leaves no machine. Change both a disposable image
and an attached ISO during start planning with real TCG guests. Confirm
both remain in prelaunch and are reaped. On a private display, change
the selected image during setup and cancel the fresh selection. Confirm
no QEMU invocation, guest panel or leftover scratch directory.
