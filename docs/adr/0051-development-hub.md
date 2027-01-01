# 0051 · Review development images across platforms

Accepted for the hosted Linux desktop on 2027-01-01. Extends
[0043](0043-library-isos.md) and [0046](0046-linux-console.md).

## Problem

A development workstation holds media in many directories and on removable
drives. Moving every disk into one folder makes the existing VM setups
hard to use. A file extension or a valid boot signature cannot tell us
which OS is installed or whether a host can run it.

## Decision

| Term | Meaning |
| --- | --- |
| Development hub | A private index of named local sources plus discovered Android SDK images. |
| Platform | An operator's description of the intended guest, independent of its disk format. |

Keep the existing machine library for browsing a single folder. In the
hub, let the operator label a disk, machine or installer without copying
it. Record the file location and identity. Check the live media when
listing and opening. Only a slot from the current view can reach setup.
Never accept a path, executable, command or device option from that view.
Forgetting a reference changes only the index. Preferences, guest writes
and approval history keep their existing owners.

Use the local x86-64 provider for Linux, Anomalous, Windows and Android
PC media. Give Windows installers a separate reviewed UEFI, memory and
disk suggestion. Discover Android SDK images separately. Their launches
must go through the Android Emulator with an explicit confirmation.
Keep iOS and macOS references visible with a Mac requirement. Prevent
them from reaching QEMU through the hub.

## Tradeoffs

An operator can mislabel an image. Review means its format can be handed
to setup, with no assurance of bootability or OS support. Replacing an
image or moving it to another drive can require re-adding it. The index
holds absolute paths, so keep it private to the host. Referencing an
Apple image provides inventory only. It cannot emulate an iPhone or
start a Mac.

## Verification

Run the [development hub checks](../../seed.md#verify-the-development-hub).
Exercise two drives, a missing or replaced file, a locked machine, a stale
selection, the Apple boundary, an SDK image, setup cancellation and an
actual disposable guest. Check the originals after removing references.
