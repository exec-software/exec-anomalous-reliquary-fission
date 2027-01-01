# 0049 · Size a saved machine for development

Accepted for the hosted Linux desktop on 2027-01-01.

## Problem

A 32 GiB install target leaves little room for a desktop, a compiler and
a checkout. A development guest can also need more than four processors
and 4 GiB of memory. Increasing the planner limits alone would let the
launcher create machines that setup, preferences or recovery could no
longer read.

## Decision

Allow 64 through 16384 MiB of RAM and one through eight virtual CPUs.
Keep the existing automatic choices for each medium and the 8 GiB blank
disk default. Offer disk steps through 64, 128 and 256 GiB in setup. The
CLI accepts whole GiB from 1 through 256 for an ISO installation. An
import keeps its measured, sector-aligned capacity up to 256 GiB.

Keep the existing record formats. Accept five-digit memory values and
twelve-digit byte counts, then check the numeric limits. Charge full
virtual capacity to the folder quota for each machine and snapshot.
Keep raw length equal to capacity and allow at most 1 GiB of additional
qcow2 metadata. Continue creating sparse raw files or formatting a
private qcow2 file before publication.

## Tradeoffs

These are per-machine limits. They do not reserve RAM or physical disk
space. Concurrent guests can exhaust the host. Verification and archival
of a large raw disk still read its logical contents, including holes.
Earlier builds can refuse machines or preferences above their limits.

## Verification

Run the Ny planner tests and the Python installation, machine, archive,
media, setup, preferences and settings session tests. Check a sparse
256 GiB raw disk at its last sector. With qemu-img, snapshot a 256 GiB
qcow2 install target, archive it and reopen the restored machine. Verify
the original, snapshot and restored copy account for 768 GiB in total.
Use the packaged launcher with `FISSION_TEST_FIRMWARE=1 tests/desk-smoke.sh`
to exercise each increase key past its upper limit on a private display.
