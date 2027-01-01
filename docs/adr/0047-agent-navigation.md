# 0047 · Review one agent navigation key at a time

Accepted for the hosted Linux desktop on 2027-01-01. Extends
[0022](0022-guest-keys.md) with a separate request path.

## Problem

An agent can ask the operator to pause a guest, but it cannot suggest a
single step through a boot menu. Even a single Enter press can confirm
an installer prompt and overwrite a saved disk. A generic keyboard grant
would leave the operator unable to tell which input they were approving.

## Decision

An operator who enables the local request pipe can review one of six
literal proposals, `key-up`, `key-down`, `key-left`, `key-right`, `key-esc`
or `key-enter`. Accept proposals only at the desk while the guest runs.
Show the exact key, guest identifier, generation, source and countdown.
Warn that Enter may confirm a destructive action. Require a fresh
**Allow once** click on the displayed revision for each press.

Give each verb its own capability in the Dimension navigation module.
Keep that module out of the Lambda layout and card catalogue. The host
matches the verb against its independent table, verifies the one-use
receipt and calls the same guarded tap used by the local viewer. After
planning, check the guest, caller, pipe, display and 30-second deadline
again before sending one key to QEMU. Use automatic release. Never
retry a refused or uncertain tap.

Optional history records the exact verb and decision under the pipe
source. A completion reply names only the action. The local classifier
keeps its four existing proposals. The pipe gains no screen, clipboard,
text entry, key sequence or monitor command access.

## Tradeoffs

Each step needs a person. The guest may change its selection while
the review is open. Approval binds the key to the running machine and
cannot guarantee a particular menu outcome. QEMU acknowledges delivery
to the virtual keyboard. The guest may ignore the event.

## Verification

Run the desk, history and admission unit tests. Exercise admission under
both the strict VM and native runtime. Check all six receipts, a swapped
key or capability, expiry, attendance loss, a replaced guest, replay and
malformed input. Confirm that Dimension's palette still contains only
profile, layout, status and lifecycle. In a private display, review a
disposable guest's keyboard events and verify that only an approved
keypress reaches it.
