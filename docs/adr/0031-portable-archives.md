# 0031 · Carry an offline disk in a single file

Accepted for the Linux development build on 2026-12-28.

## Problem

Fission's [machine and snapshot directories](0011-offline-snapshots.md)
need private permissions. A USB drive mounted as exFAT can present every
directory and file as 0755. Copying a sparse installation disk there can
also consume the full capacity of an almost empty disk.

## Decision

Add operator-only `archive`, `check-archive` and `restore-archive` commands.
Read a locked, powered-off machine or a checked snapshot. Write a single
`.fission-archive` file. Explicit `--allow-shared` consent is required
before writing guest data if other users could read the file. Keep all
normal machine, settings, snapshot and history permission checks.

The first line is ASCII with one space between fields and an LF ending.

```text
fission.archive.v1 <raw|qcow2> <virtual-bytes> <file-bytes> <sha256>
```

One zlib stream follows. It must produce exactly the recorded file
length. The lowercase SHA-256 covers the original disk bytes, counting
holes as zeroes. The final 32 bytes are the binary SHA-256 of the entire
header (including LF) and compressed stream. No other bytes are allowed.
The first prototype checked only disk bytes. A one-bit change in a test
file on exFAT still yielded the same disk. The file checksum covers such
changes and the recorded geometry. Keep virtual capacity separate from
the length of a qcow2 file. There are no stored paths, permissions,
configuration, attachments or approvals.

Read back the staged archive before publishing it without replacement.
Bound decompression per block and in total. Restore directly into a new
private machine under the destination folder's capacity limit. Check
the resulting disk, including its digest, before publication. Never
offer an archive to the VM provider as boot media.

## Tradeoffs

Compression and verification cost CPU and extra reads but avoid a
second local disk copy. Archive files use filesystem space outside
managed capacity limits. They are unencrypted. The checksum detects
accidental damage. Anyone able to replace a file can replace the checksum
too. Use trusted storage and sources.

## Verification

Check raw and qcow2 rollback with a write-witness guest. Test sparse
data, bounded expansion, corrupt streams, busy sources, quota refusal,
existing names and cleanup. On an exFAT drive, check the permission
refusal before opt-in, verify the written file, restore to a Linux
filesystem and compare disk bytes. Exercise the relocated package
without the SDK.
