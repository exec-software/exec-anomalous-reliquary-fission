# 0033 · Browse a machine folder before setup

Accepted for the hosted Linux desktop on 2026-12-28.

## Problem

A folder of powered-off machines, snapshots and portable archives is
awkward to navigate through a file picker. Every machine has the same
marker filename. A removable drive can also change between listing a
folder and reviewing an item.

## Decision

Use one explicit folder as a machine library. Inventory its immediate
machine and snapshot directories and portable archive files. Show busy
and unavailable entries in place. Do not mount drives, search the home
directory, remember paths or create a second database. Offer a text
listing, JSON for scripts and a paged Ny window for local operators.

A listing is a point-in-time observation. Release guest locks while the
operator browses. Keep the directory and the observed identities in the
host. The window sees bounded labels and metadata. It can request a row
from the current filtered page, refresh, open the usual picker or close.
Reserve unique labels across pages. When names of the same type look
alike, add a number and ask the operator to confirm the exact escaped
filename before opening the item. A refusal returns to the list.
Recheck the selected folder and disk before transferring the locked
selection to setup. A replacement or a changed disk requires a new
review. Check and Restore still verify the full disk. Only setup can
start a VM. No assistant gains a new command.

## Tradeoffs

An explicit refresh keeps background I/O off removable media. The view
is limited to 256 candidates to bound the review record. Large collections
can use separate folders. A ready row means the disk passed the opening
checks during the scan. Read saved preferences only on selection and
return to the library on failure. The scan cannot tell who created the
disk or whether its contents are safe to boot. JSON retains exact names.

## Verification

Test empty, mixed and busy libraries, malformed items, replacements
after review, links, theme and page changes, and refused row replies.
Exercise a relocated package on a private display with the SDK removed
from its environment. Return to the library from setup without booting,
then explicitly boot a disposable machine on a removable Linux volume.
