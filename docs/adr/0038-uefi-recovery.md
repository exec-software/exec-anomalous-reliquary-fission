# 0038 · Recover saved UEFI settings with the disk

Accepted for the hosted Linux provider on 2026-12-29. Amends
[0011](0011-offline-snapshots.md), [0031](0031-portable-archives.md)
and [0037](0037-saved-uefi-variables.md).

## Problem

A guest may rely on a boot entry in its private firmware store.
A byte-perfect disk recovery can still leave that guest at the UEFI
shell. A backup needs to capture both parts of the powered-off machine.

## Decision

Keep writing and reading v1 for machines without saved firmware. When
a store exists, require v2. Both descriptors are one ASCII line ending
in LF. Sizes are positive decimal bytes and digests are lowercase
SHA-256 hex. The disk digest retains its existing meaning.

```text
fission.snapshot.v2 KIND CAPACITY DISK_SHA256 VARS_SIZE VARS_SHA256
fission.archive.v2 KIND CAPACITY DISK_SIZE DISK_SHA256 VARS_SIZE VARS_SHA256
```

In a snapshot, store the bytes in a private `uefi-vars.fd` beside the
disk. In an archive, append them to the disk within the same zlib
stream. Retain the binary SHA-256 trailer over the header and compressed
stream. Verify the two payloads separately. Accept no names from the
backup. Require a nonempty page-aligned store smaller than half of
the 4 MiB firmware pair. This bounds memory and allows offline recovery
without installing OVMF.

Hold the selected bundle lock, check the store identity around copying
and refuse a missing, changed, unsafe or undeclared store. Stage the
disk and store together, verify both copies and publish the directory
without replacement. Hand setup the new machine with UEFI selected.
The host checks compatibility with its own template at launch.

## Tradeoffs

Older readers reject v2. The saved variables can include machine-specific
data. Treat every backup as private and unencrypted. Checksums detect
damage but cannot establish provenance or firmware compatibility.
Keep host firmware code, memory, resource defaults and approvals out of
both formats. Folder quotas continue to charge virtual disk capacity.

## Verification

Keep v1 fixtures readable. Check raw and qcow2 disks, malformed lengths,
component corruption, store replacement, incomplete writes and refusal
without a published destination. Boot a disposable EFI guest that writes
its own variable. Recover a snapshot, a direct archive and an archive of
the snapshot. Require a new process to find the same variable on first
boot in each copy. Check the original and backup remain unchanged.
