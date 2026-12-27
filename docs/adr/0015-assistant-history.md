# 0015 · Keep an optional private history of assistant reviews

Accepted for the Linux development build on 2026-12-27.

## Problem

After the window closes an operator cannot see which assistant requests
they declined, which passed Dimension and which effects QEMU confirmed.
A successful admission alone says nothing about the outcome at the guest.

## Decision

Offer `--record FILE` for one attended desktop session with a local model
or request pipe. The operator chooses a new file in an existing private
directory. Logging is off by default. Keep a bounded, append-only sequence
of observations from the host. The read-only `history` command and Ny
window present one row per assistant proposal.

Record the public display alias, input channel, UTC time, guest generation,
fixed action and operator decision. Record the public one-use tag only
after the private worker verifies its Dimension receipt and exits cleanly.
Sync that observation before calling the provider. Recheck the live
binding and deadline at dispatch. Record the provider outcome separately.
A saved guest's ACPI request remains a request even if it exits later.

Declining, withdrawing, disconnecting or expiring a proposal cannot issue
a grant. A missing outcome stays unconfirmed. If a requested recording
fails, block further assistant actions and keep manual controls available.
No prompt, model path, guest state, media path, private binding or
executable instruction belongs in a record. Nothing reads it for
authorization. The reader needs no VM, model or live admission session.

## Tradeoffs

One file covers up to 256 reviews. Synchronous writes add latency on
the attended path. The record is local evidence of the host's observations.
It cannot independently revalidate a revoked receipt, authenticate a
person, or detect all edits by the owning Linux account. Keep the folder
under trusted parents. There is no system service or automatic retention.

## Verification

Use a private display and a disposable guest. Inspect denials, timeouts,
provider refusal, a completed action and an ACPI request. Disconnect a
caller and change the target during planning. Refuse malformed histories,
indirect paths, public files and overwrites. Simulate a write failure on
either side of dispatch and verify that manual controls survive. Review
the result in the relocated package without an SDK, guest or model.
