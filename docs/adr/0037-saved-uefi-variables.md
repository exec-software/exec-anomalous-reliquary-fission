# 0037 · Keep UEFI variables with a saved machine

Accepted for the hosted Linux provider on 2026-12-29. Amends
[0036](0036-uefi-boot.md) for saved machines.

## Problem

An installer can register its loader in a UEFI boot entry without
installing a fallback loader. Discarding that entry on shutdown can
leave an intact disk that no longer boots automatically.

## Decision

Give each saved machine that boots with UEFI its own `uefi-vars.fd`.
Its presence makes UEFI the default whenever the boot source supports
it. A BIOS override leaves the file alone. A disc with a single mode
still determines the boot path. Selecting UEFI in setup or saving
resource defaults alone does not create firmware state.

Bind the file to the locked directory and the reviewed file identity.
Require a private, single-link regular file matching the host variable
template length. Stage the first copy in the same directory, sync it,
and publish without replacement at the first start boundary. Discard
unused staging on cancellation. Keep the file once a start could have
run, even if the monitor reply is lost. Flush it after QEMU exits.
Only the code and variable file descriptors reach the flash devices.
The caller supplies neither path. Temporary guests still use an
anonymous copy. Secure Boot stays off.

For a UEFI installer, give the optical drive first priority and the
target disk second using [QEMU device boot indices](https://www.qemu.org/docs/master/system/bootindex.html).
With an existing store, the legacy one-time CD option could boot the
old disk instead. Ranking only the CD could leave the subsequent
disk boot at the firmware shell. Keep the BIOS setup unchanged.

## Tradeoffs

Firmware writes share the saved disk's persistence and failure model.
Forced power loss may interrupt a write. The separate store adds a
small fixed cost outside the virtual disk capacity quota. This choice
keeps the original machine descriptor and Dimension resource format.
Disk snapshots and portable archives remain disk-only. A restored
machine needs a fresh UEFI store and may require selecting its loader
again. The host checks file identity, privacy and length. It cannot
detect every firmware format change of the same length. There is no
automatic migration or reset of a store.

## Verification

Boot a disposable EFI program that writes and reads back its own
nonvolatile variable. Require a distinct event on a later process
that finds the value. Cover raw disks, an attached installer, distinct
machines, temporary sessions and disk-only recovery. Check that an
unavailable provider, a failed first frame, a refused start and a
changed file cannot publish an unintended store. Test the relocated
package with no SDK and compare the original images and OVMF pair.
