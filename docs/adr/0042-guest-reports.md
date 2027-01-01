# 0042 · Show guest milestones separately from VM state

Accepted for the hosted Linux desktop on 2026-12-31.

## Problem

A local Anomalous image emitted `boot.ready` and then reported a fatal
kernel exception. QEMU stayed running with a plausible frame on screen.
An operator saw a running VM and a shell readiness check waited until
its timeout. Other images deliberately exercise recoverable exceptions.

## Decision

Use the existing bounded COM1 reader. Accept one schema 1 JSON object per
complete line, up to 8192 bytes including the newline. Discard ambiguous
objects with duplicate keys. Map four informational events to fixed
labels. Keep a specific milestone when a generic boot notice follows it.
Only a fatal `kernel.exception` or `kernel.exception.nested` with the
disposition `halted` ends observation for this VM. Keep draining the port.

Add an optional eighteenth field to the private desk snapshot. When there
is a report and no stream, put `-` in the transport field. Preserve both
older layouts for guests with no report. The Ny window maps the code to
its own text. The report cannot advance the control revision, authorize an
action, enter an assistant reply or alter QEMU state.

Resolve a requested serial event in wire order. A preceding halt fails the
wait unless that exact exception event was requested. During verification
with an event, keep checking for a reported halt through settling and the
pause before capture. Include only the known exception name and an optional
integer vector from 0 to 255 in a failure. Leave lifecycle-only checks and
the interactive desk under operator control.

## Tradeoffs

The guest can lie, omit events or stop after a successful check. A reported
frame does not prove input works. The first halt stays visible for this VM
even if guest software later sends other messages. A fresh VM starts with
no report. Fission keeps no serial transcript.

## Verification

Run the [guest report checks](../../seed.md#verify-guest-reports). Exercise
both a contained fault and a fatal halt with a disposable guest. Confirm
that an unrelated event wait fails before its deadline and that the desk
can still pause, resume and end the VM.
