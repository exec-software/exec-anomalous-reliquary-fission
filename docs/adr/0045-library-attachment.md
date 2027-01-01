# 0045 · Attach a library disc to a saved machine

Accepted for the hosted Linux desktop on 2026-12-31. Extends
[0043](0043-library-isos.md) and [0044](0044-library-search.md).

## Problem

An operator working on a saved machine may need a recovery disc from the
same folder. The general file picker lacks the library's firmware labels
and information about unavailable discs. Opening a disc directly from the
main library starts a different setup workflow.

## Decision

In saved-machine setup reached through the library, **Attach ISO** opens
a second view of that library. Scan only discs while counting every
recognized entry against the usual folder limit. Keep the machine locked
and its setup edits in memory. Give this view its own page and search.
**Other ISO** opens the file picker for a disc elsewhere. Direct launches
continue to use the file picker.

Use `attach` in the private header and reply where a normal library would
name a type filter. The window exposes no type tabs or shortcuts and both
sides reject non-disc rows. The host refuses a reply that crosses between
the two views. Each refresh retires the prior inventory. Recheck a
registered launch around the list and file picker.

The host resolves a filtered slot, confirms ambiguous names and opens
the matching disc through the held folder. Keep its read-only descriptor
through setup and Start. The displayed name never selects a file. Return
to the locked machine for a separate Start decision. An installer can
write to the saved disk. Ejecting the disc or leaving setup releases it.

## Tradeoffs

Discs outside the folder take one extra click. This keeps browsing within
the chosen library until the operator requests another location. Rescanning
may take time on removable storage. The picker does not keep a permanent
attachment or change the machine's saved boot preferences.

## Verification

Run the [attachment checks](../../seed.md#verify-library-attachment).
Check both cancellations, unavailable discs, edits before Start,
registration withdrawal, the original machine search and a visible
optical boot on a disposable saved disk.
