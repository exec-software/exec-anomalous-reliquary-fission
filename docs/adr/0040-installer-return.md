# 0040 · Review the saved disk after an installer exits

Accepted for the hosted Linux desktop on 2026-12-29. Extends
[0039](0039-qcow2-installation.md).

## Problem

Fission ends a session when a guest requests a reboot. An installer
often does this at the end of an installation. The desktop then closes
and the operator must find the saved machine to continue. A successful
QEMU exit alone cannot tell us whether an OS was installed.

## Decision

When a guest ends an ordinary desktop installation or repair session
cleanly, detach the ISO and return to setup with the saved disk selected.
Keep the directory and disk locked. Recheck their identities and the
firmware store before showing the machine. Rebuild the plan from the
machine's saved resources and boot settings. Preserve the operator's
display choice and theme.

Require an explicit Start for a second boot. The new session gets its own
display state and guest identity. An operator power request, a forced
stop, a failed run or an outstanding review ends the flow. Sessions with
a catalogue registration, assistant, request pipe or recording stay
single-use. Direct desk and command-line sessions keep their existing
exit behavior.

QEMU can close its monitor just before its process exits. If a status
read or screen capture loses the connection, wait up to two seconds for
the same child to exit. Apply the normal exit checks only on status zero.
Never retry a command. A failed action, truncated reply, timeout or
nonzero exit remains an error.

## Tradeoffs

Returning to setup adds a step when the operator meant to power off
inside the installer. Escape leaves the machine off. Keeping the disk
locked avoids opening another machine under the original name. Setup
cannot certify that the disk is bootable. A fresh review also lets the
operator reattach a disc when the next stage needs it.

## Verification

Exercise new and existing saved machines, cancellation, changed disks
and firmware, explicit shutdown and failed sessions. Install from an
ISO on a private display, observe a powered-off machine in setup, and
check a new disk-only session after Start. Verify the same workflow
with a full Linux install and a writable UEFI store. See the
[reproduction steps](../../seed.md#verify-the-first-boot-after-installation).
