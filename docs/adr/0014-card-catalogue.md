# 0014 · Register the packaged overview in a private catalogue

Accepted for the Linux development build on 2026-12-27.

## Problem

The Fission declaration projects two cards into a Lambda window. It does
not record which build an operator reviewed. A replacement can keep the
same public version and declaration. Lambda's installed Linux host still
has fixed slots for Monitor and Signal.

## Decision

Ship a native Ny host for Dimension's inventory, Reactor and Lambda
placement bridge. Keep a dedicated, explicitly initialized catalogue
outside the packaged prefix. It has one slot for Fission, owned by the
local operator. A plan describes the entire proposed installation or
withdrawal. Publishing requires the exact reviewed proposal digest and a
fresh measurement against the same prior inventory. Opening a catalogue
never initializes missing or damaged state.

Measure the packaged files by relative name, type and content, including
the fixed launcher link. A move preserves the measurement. Use the
published revision as the edition's object version. On each listing,
restore the installed edition from the measured package, check all four
Reactor commands and place the complete overview into a fresh Lambda
tile. Verify the two card identities, order and geometry with the same
rules as the guest window. Keep the host module headless.

The explicit catalogue launcher checks the installation before showing
its overview, on entry to setup and before launch. A changed build or
withdrawal requires a new review. Opening a card gives no VM rights.
The guest provider still requires the existing attended, one-use
decisions. Withdrawal stops future catalogue opens. It never powers off
a guest or disables direct use of an unpacked development build.

## Tradeoffs

The operator already trusts the running launcher, package, SDK and
private Linux storage. This detects changes between uses. It cannot
authenticate a publisher or a person, prevent replacement of the whole
store, or protect against a hostile process running as the same user.
Keep the package stable during use. The inventory holds references and
checksums only. This local catalogue leaves the installed Lambda shell,
its trusted registrations and the live desktop unchanged.

## Verification

Use a relocated Linux build without an SDK. Check an empty catalogue,
a reviewed activation, search, atomic two-card placement and withdrawal.
Change a runtime file without changing the declaration. Check that stale
approval and launch fail, including withdrawal during setup. Verify the
old snapshot survives refusal and that a new plan can replace the build.
Exercise cancellation and a real boot from the catalogue on a private
display. Check that approval and denial still control guest actions.
