# 0016 · Retire catalogue assistants when the reviewed build changes

Accepted for the hosted Linux build on 2026-12-27.

## Problem

The personal catalogue checks the chosen edition before launch. A local
assistant could still propose an operation after the operator withdrew
that registration or installed a different build under the same name.
Closing the VM in response could lose work.

## Decision

Keep the exact reviewed registration for the lifetime of an assistant
opened through the catalogue. Check the private directory, lock file and
snapshot against the ones reviewed at launch. Remeasure the installed
package for each proposal and admission. Use Dimension's inventory
wrappers to restore the reviewed edition, issue and consume the exact
one-use approval, verify its receipt and revoke the binding. Never retry a
failed catalogue admission through the direct session API.

Do not hold an inventory lock while a person decides or the model runs.
The worker closes its inventory before reporting an allowance. The host
then takes the same nonblocking Linux inventory lock at the final provider
guard. Recheck the original snapshot, installation, attended subject and
deadline after planning and hold the lock through the guest operation.
A busy lock must refuse the current operation.

Withdrawal, replacement or loss of the reviewed installation cancels
assistant work and disables suggestions for that window. Reinstalling
identical bytes creates a new registration and requires a fresh launch.
Keep operator controls, saved disks and already running guests available.
Direct desktop sessions keep their existing approval policy.

## Tradeoffs

The extra checks cost local reads at decision time. The installed package,
its parents and the local operator remain trusted. Linux advisory locking
serializes cooperating inventory users. It cannot protect against an
account owner replacing executing code or rolling back all stored state.
No registration can authenticate a person or grant a VM action.

## Verification

Test the direct and inventory paths in native and interpreted Ny. Check
wrong editions, caller mismatches, replay, damaged state, lost attendance
and withdrawal between admission and QEMU dispatch. Verify contention
against the actual Dimension writer. On a private display, approve a
real offline suggestion, withdraw a pending one, and reinstall the same
build. The pending action must leave no receipt or guest effect. Manual
controls must remain usable.
