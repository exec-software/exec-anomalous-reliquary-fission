# 0011 · Restore an offline disk snapshot into a new machine

Accepted for the Linux development build on 2026-12-27.

A snapshot is an independent copy of one powered-off saved disk. The
operator chooses its location. No guest, request pipe or assistant can
create or restore one. The machine stays locked during capture. A snapshot
does not contain RAM, configuration, attached media or admission state.

Use a private `NAME.fission-snapshot` directory with a `snapshot.fission`
descriptor and `disk.img` or `disk.qcow2`. The directory and files have
the same ownership and mode requirements as a saved machine. The descriptor
is a single ASCII line ending in LF.

```text
fission.snapshot.v1 <raw|qcow2> <capacity-in-bytes> <sha256>
```

The lowercase SHA-256 covers every byte of the disk file, including zeroes
in sparse regions. The virtual capacity of a qcow2 disk can differ from its
file length. The digest detects accidental changes. A person who can
replace both files can also replace the digest. Use only trusted snapshots.

Restore checks the copy against the recorded digest before publishing a
new machine. It never overwrites a machine, depends on the original disk,
or boots a guest. The operator reviews the restored machine before starting
it. A snapshot of an unclean shutdown can contain an inconsistent filesystem.
Power down normally first and allow space for an independent copy.

Verify with a generated guest on raw and qcow2 disks. Check independent
boots after removing the original, refused concurrent use, a changed byte
blocking publication, and cancellation before any guest starts. Exercise
the same operations in the relocated Linux package.
