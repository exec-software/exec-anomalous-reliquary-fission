# 0032 · Back up and recover disks in desktop setup

Accepted for the Linux development build on 2026-12-28.

## Problem

A portable archive is useful for moving disks to removable storage.
Leaving setup to use the CLI requires giving up the lock on the reviewed
disk. An exFAT destination can also make the entire disk readable to
other users. The operator needs to make that decision for each export.

## Decision

Offer Archive on powered-off machines and snapshots. The host retains the
selected disk and chooses a destination through a local file dialog.
Check the actual permissions on an empty staged file. If others can
read it, ask for explicit consent with Cancel as the default. Recheck
the destination after the question. Never offer an override for a file
other users can modify. The Ny setup reply cannot carry a path or consent.

Open an [archive](0031-portable-archives.md) in the offline recovery
view. Show the file size, virtual capacity and recorded disk digest.
Keep the selected file open. Check and Restore both verify the archive
and disk. Suggest recovery under the operator's home directory. Publish
only a new private machine, then require a separate Start decision.
These operations grant no assistant rights and require no running guest.

## Tradeoffs

The extra confirmation interrupts export on shared storage. Each
confirmation covers only one destination. Checksums detect damage but
cannot establish provenance. Only open trusted archives. The existing
CLI remains available for headless and scripted transfers.

## Verification

Exercise export, cancellation, check and recovery in a relocated Linux
package on a private display. Verify both saved and snapshot sources.
Check a readable USB destination with and without consent. Refuse
changed files, invalid setup replies and existing destinations. Compare
the restored disk with its source and confirm recovery stops at setup.
