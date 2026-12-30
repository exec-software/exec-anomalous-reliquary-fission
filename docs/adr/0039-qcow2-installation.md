# 0039 · Install from an ISO onto a qcow2 disk

Accepted for the hosted Linux provider on 2026-12-29. Extends
[0010](0010-saved-machines.md) and [0037](0037-saved-uefi-variables.md).

## Problem

Saved qcow2 machines can boot their disks but cannot start a recovery
disc. Installing an OS on a new qcow2 disk also requires preparing the
disk outside Fission. Changing the disk controller between installation
and the next boot can leave the installed system unable to find its disk.

## Decision

Keep raw as the default installation target. Offer qcow2 only for a new
blank disk from an installer ISO. Preserve the format and capacity of
every ordinary disk copy. Ny validates the requested format and capacity.
The host checks both before using the matching machine profile.

Charge the selected virtual capacity before staging any disk. For a new
qcow2 target, pass only the empty, private disk descriptor to the host's
`qemu-img` with a fixed format and byte count. Validate the resulting
standalone disk and its geometry before publishing the machine. A
missing tool or failed creation leaves no destination. Existing machines,
raw installation and disk copies do not need that tool.

Use the same VirtIO disk controller as a normal Lambda profile boot.
Attach an independently pinned, read-only ISO only for the reviewed
session. The disc determines the available firmware modes. Put the
disc first and the disk second under UEFI, including when the saved
store already contains a working disk entry. Disk writes and firmware
settings belong to the saved machine. The ISO is never saved with it.

## Tradeoffs

The qcow2 disk starts small and grows with guest writes. Its full virtual
size still counts against the folder limit. The installer and installed
OS both need a VirtIO block driver. Keep raw available for guests without
that driver. The host supports no backing file, external data file or
caller-selected image options.

The desktop offers **Disk format** only after **Save machine** on an
ISO. The CLI accepts `create --disk-format raw` or `qcow2`. An optional
format field follows the firmware choice in setup. The Ny storage
planner echoes the explicit format with the approved capacity. The
original replies remain valid for default raw installation and clones.

## Verification

Install from a generated read-only BIOS disc, remove the ISO and verify
the installed guest boots from the qcow2 disk. Check an EFI installer
can boot before a previously booted disk, then eject it and find the
original variable. Exercise the keyboard and mouse in setup, quota
refusal, missing or failed tools, malformed output and both limits on
capacity. Check the published images independently with `qemu-img check`.
