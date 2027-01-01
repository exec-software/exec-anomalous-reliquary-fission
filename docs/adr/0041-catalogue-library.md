# 0041 · Browse a machine library from the reviewed overview

Accepted for the hosted Linux desktop on 2026-12-31. Extends
[0019](0019-reactor-launcher.md).

## Problem

Reactor opens the reviewed Fission cards, but the file picker makes an
operator find an individual machine marker. Opening the library separately
loses the registration that the operator just reviewed.

## Decision

Offer **Machine library** (L) and **Open image** (O) on menu launches
and plain `cards open STORE`. Add a single optional `browse` field to
the private placement record. Keep the five-field record for a supplied
image, assistant or recording. Only accept the exact `library` reply
when the host offered it. The host's directory picker supplies the path.
No folder, model or guest appears in the pinned entry.

Use the normal library and setup loop, including its descriptor checks
and locks. Retain the original registration. Check it again after the
folder picker, around each scan, before opening media and before acting
on setup. Cancellation releases the selection. Start remains a separate
decision. A withdrawn or replaced registration requires a fresh launch.

Current nested Lambda desktops can pick up menu changes during a session.
Test the live catalogue and its keyword file as a pair. Older desktops
can still discover the same entry at startup. Unpinning removes a shortcut.
Withdrawal changes the registration itself.

## Tradeoffs

The picker asks for a folder each time. This keeps the menu portable
across libraries and avoids persisting a private path. Rechecking the
build costs extra reads. An open screen can remain visible until the
next interaction. The direct Anomalous seat still needs an installation
and launch contract.

## Verification

Run the [Reactor checks](../../seed.md#verify-reactor-activation) in a
private graphical session. Check the exact placement and both chooser
routes. Verify removal, stale token refusal and re-pinning. Withdraw the
registration during browsing and confirm no provider starts. Open a
fresh registration and boot a disposable saved disk after explicit Start.
