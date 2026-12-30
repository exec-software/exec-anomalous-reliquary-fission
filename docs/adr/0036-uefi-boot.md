# 0036 · Choose firmware for one guest boot

Accepted for the hosted Linux desk on 2026-12-29.

## Problem

A bootable optical disc can offer a legacy BIOS boot image, a UEFI
boot image or both. Requiring a BIOS default entry prevents an
EFI-only installer from reaching the setup window. Always picking UEFI
would change how existing installations boot.

## Decision

Inspect the pinned El Torito catalogue for supported boot options.
Keep BIOS first on dual discs and disks. Select UEFI automatically for
a supported EFI-only disc. The attached installer takes precedence
over its target disk. Let the operator pick a compatible firmware for
one launch from setup or with `--firmware`. Ny checks the request
against the medium and the host observation. Refuse an unavailable
choice without trying a different firmware.

Use the Linux host's standard x86-64 OVMF 4 MiB pair. The provider
opens firmware code read-only and copies the factory variables into
a private writable file for one QEMU process. No input selects a
firmware path. Do not forward firmware choices to the assistant,
machine settings, snapshots or archives.

Read at most one 2 KiB catalogue block. Require the validation checksum
and bound the image on the disc. A single bootable EFI no-emulation
entry may be the default or part of a complete section chain. Follow
[UEFI's optical media rules](https://uefi.org/specs/UEFI/2.11/13_Protocols_Media_Access.html)
for sector counts zero and one. Keep a valid BIOS default available
even when the optional sections are unsupported.

## Tradeoffs

The firmware list describes the catalogue. It cannot prove that a
particular operating system will start. Disk images can request
either mode because a boot signature does not determine the firmware.
This first implementation uses ordinary UEFI without Secure Boot.
Guest firmware settings and boot entries expire at shutdown. A saved
guest needs a working fallback loader to boot again without its
installer. Virtual disk writes follow the existing persistence rules.

## Verification

Use generated optical images with an EFI default or a separate EFI
section. Require distinct serial events for BIOS and UEFI boots.
Confirm an EFI application runs from a raw disk and a read-only
installer attached to a private disk. Check the factory files and
source image before and after independent sessions. Exercise
cancellation, unsupported choices and fresh setup after changing
media. Repeat with the relocated application without the SDK.
