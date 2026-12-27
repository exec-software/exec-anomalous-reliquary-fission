# 0013 · Limit the virtual disk capacity in a folder

Accepted for the Linux development build on 2026-12-27.

## Problem

A saved machine has a size limit, yet several independent disks and
snapshots can promise more space than the operator intended. Sparse raw
disks and qcow2 files can grow after creation. Charging only the bytes
currently allocated would hide that commitment.

## Decision

Make the existing destination folder the unit of accounting. The operator
can view use, set a whole GiB limit from 1 through 65536, or clear it.
Keep a single owner-only regular file named `.fission-quota` with the
ASCII line `fission.quota.v1 <GiB>` and LF. Absence means unlimited.
Read-only inspection never creates a file. A new limit must cover every
existing direct child machine and snapshot.

Count the full virtual capacity of each immediate `.fission` and
`.fission-snapshot` bundle. Check its descriptor and disk geometry under
a pinned folder, including while a guest runs. Keep the disk and snapshot
formats unchanged. Recount at each admission, so moves and removals need
no ledger repair. A damaged record or ambiguous bundle blocks additional
allocation in a limited folder. No guest or assistant can edit this policy.

Serialize quota changes and limited admissions on the destination folder
through atomic publication. Check before creating a staging directory or
copying data. Release the folder lock before guest review or execution.
The desktop reviews a pinned folder and applies a change only to the
reviewed usage and limit. Offline inspection, snapshots and recovery
work without an SDK or a guest provider.

## Tradeoffs

A scan costs one metadata check per bundle. A busy folder can require a
retry. Subfolders have independent policies. Manual moves can put a folder
over its limit. Report that state and block new copies while preserving
normal use and recovery elsewhere. This is a cooperative Fission admission
rule. It reserves no physical space, counts no filesystem overhead and
cannot stop outside writers. Report filesystem space separately.

## Verification

Exercise a sparse installation disk, a qcow2 machine and a snapshot.
Check exact fit, concurrent admission, failure cleanup, a live sibling,
external moves, a damaged descriptor and independent recovery. In the
relocated package, inspect the folder from setup, cancel and apply edits,
and confirm a refused copy leaves no new disk and starts no guest.
