# 0052 · Review and launch one Android application

Accepted for the hosted Linux desktop on 2027-01-01. Extends
[0050](0050-android-emulator.md) and [0051](0051-development-hub.md).

## Problem

A booted Android device is useful for development only when it can run a
particular build. A host ADB client might contact another emulator or a
physical phone. Reopening an APK by name after confirmation can install a
different build if a build system replaces the file.

## Decision

| Term | Meaning |
| --- | --- |
| Reviewed APK | A bounded, sealed copy of a single application package, identified by its byte count and SHA-256 digest. |

Keep the existing empty-device launch. Offer a separate install action
on installed SDK rows. Let the operator pick a local APK and review its
basename, byte count, digest, exact image ID and disposable lifecycle.
The command line also requires explicit disposable mode. There is no
saved approval, host device selector, shell input or agent grant.

Copy at most 512 MiB from a pinned regular file without following links.
Reject a source that changes during the copy. Seal the copy in memory
before review. Only those bytes cross into the private namespace under a
fixed filename. Android's package manager validates the package. The
host neither unpacks it nor selects a launcher from its contents.

Run the SDK's ADB server and client inside the same isolated namespace as
the fresh emulator. Wait for boot completion and install one package.
Require one new package, match the installed base APK to the reviewed
digest, then ask Android to start that package's launcher activity.
The worker reports a constrained application ID only after Android
confirms the start. A failed or ambiguous result ends the temporary
device. Headless verification closes it on success too.

## Tradeoffs

Copying the file before review costs memory and time. Bubblewrap also
copies the sealed bytes into a read-only mount. A digest identifies bytes
and does not establish the publisher's identity. Trust the host SDK and
the selected emulator image. This route is for launchable, single APKs.
Split packages, bundles, system app updates, automatic runtime permission
grants and host debugging are outside the contract. A reported launch
does not establish long-term application health.

## Verification

See [the deployment checks](../../seed.md#verify-android-app-deployment).
Build the example with a temporary signing identity. Verify the sealed
bytes persist across a source replacement, a wrong digest refuses launch,
and a stale selection cannot become a new install. Exercise the headless
and windowed paths with a fresh API 36 guest. Check the visible app and
its counter, refusal of a malformed package and cleanup after exit.
