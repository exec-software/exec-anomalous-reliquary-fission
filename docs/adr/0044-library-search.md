# 0044 · Search visible machine library names

Accepted for the hosted Linux desktop on 2026-12-31. Extends
[0033](0033-machine-library.md) and [0043](0043-library-isos.md).

## Problem

The library shows six rows per page. Finding one disc in a full folder
can take 43 pages. The operator needs to narrow the list while keeping
the link between each displayed row and the media the host inspected.

## Decision

Compute the display labels and resolve collisions once per scan, before
applying filters. The Ny window keeps the parsed rows and lowercase
labels in memory. Each edit applies a literal, case-insensitive substring
match alongside the current type and returns to page one. Typing goes to
the field alone. Enter finishes editing. Changing the list cancels an
outstanding pointer press.

Append an optional `|query` to the private library header and to the
reply after the theme flag. Omit the suffix for an empty search.
Accept 1–32 printable ASCII characters excluding the field separator.
The host repeats both filters on the same labels, checks the page, slot
and availability, and retains the original filename confirmation for
aliases. The selected row still goes through the usual media checks.

Keep the query with the view during refresh and setup. Clamp the page
if the new scan has fewer results. Closing the library drops the view.
The query never enters guest configuration, assistant requests or the
command-line inventory.

## Tradeoffs

Filtering up to 256 labels avoids filesystem reads while typing. It
cannot find text omitted from long names or characters replaced for
display. Matching only visible text lets the host and window agree
without sharing full paths. The text and JSON listings retain full names.

## Verification

Run the [library search checks](../../seed.md#verify-library-search).
Exercise a page change, an unavailable entry and an alias. Check that a
held pointer cannot select a different item after typing and that
finishing a search never starts a guest.
