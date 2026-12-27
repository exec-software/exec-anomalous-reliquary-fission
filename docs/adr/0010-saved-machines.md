# 0010 · Give each saved machine its own disk

Accepted for the Linux development build on 2026-12-27.

Ordinary images remain disposable. Explicit creation makes a private
`NAME.fission` directory. A raw or standalone qcow2 source gets an
independent copy. An ISO gets a sparse raw disk and a read-only CD for
installation. Ny permits 1 to 32 whole GiB for a blank disk, defaulting
to 8 GiB. Copies retain the source capacity, up to 32 GiB. Sparse
allocation cannot guarantee free space.

The directory contains a fixed `machine.fission` entry with a single ASCII
line, for example `fission.machine.v1 raw 8589934592` followed by LF.
The kind selects exactly `disk.img` or `disk.qcow2`. The last field is the
logical capacity in bytes. The provider pins the disk and holds an exclusive
lock. No paths, identities, settings or approvals are stored. Reopening
boots the disk again. RAM is never restored.

Guest disk writes persist as they happen. Prefer shutdown inside the guest.
A reviewed shutdown on a running saved machine requests ACPI power off.
The guest can ignore it. There is no automatic escalation. Immediate power
loss needs a separate operator decision and risks file corruption. An
assistant cannot force a saved guest off or select its storage.

The Linux adapter trusts its operator and offline media. Owner checks and
locks cannot prevent another process with the same privileges from editing
a file directly. Back up the whole directory while powered off.
