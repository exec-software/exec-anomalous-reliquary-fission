# 0043 · Review bootable ISOs in the machine library

Accepted for the hosted Linux desktop on 2026-12-31. Extends
[0033](0033-machine-library.md) and [0036](0036-uefi-boot.md).

## Problem

An operator with a folder of installers has to open each file separately
to see which firmware it supports. A filename cannot establish that an
image is bootable or that the same disc is still present after browsing.

## Decision

Include direct children with a case-insensitive `.iso` suffix in the
existing 256-item inventory. Resolve each candidate through the held
directory. Use the read-only media probe and require an El Torito boot
entry. Never fall back to a hard disk or parse qcow2 tables while
browsing a file named as a disc. Leave unsupported entries unavailable.
Count the names before probing any file.

Report `category=iso` and the source length in bytes as `capacity`. Only
optical rows add `boot_modes` to JSON. The private library record keeps
five fields. Its format field carries `bios`, `uefi`, `both` or `-` for
an unavailable disc. The Ny display can return only a slot in a filtered
page. The host retains the full name, identity, version and boot modes.

Reopen the selected disc read-only and compare it with the observation
before passing the descriptor to setup. A changed selection returns to
the library. Keep the reviewed descriptor through Start. A renamed file
cannot redirect a launch to another disc. Setup still requires a separate
Start and a separate destination for installation. Only managed virtual
disks and snapshots consume the folder's virtual capacity allowance.

## Tradeoffs

Listing reads a bounded portion of each candidate, which can take time
on removable media. The catalogue describes firmware entries and cannot
verify OS integrity or promise a successful boot. Use Open image for
discs under other names and for standalone hard disk images.

## Verification

Run the [ISO library checks](../../seed.md#verify-the-iso-library).
Include a mixed folder, malformed images, same-content replacement,
an edit during setup and a real TCG boot. Verify the source bytes,
filter, launch count and guest display.
