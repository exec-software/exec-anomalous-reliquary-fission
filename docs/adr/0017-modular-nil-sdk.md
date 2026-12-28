# 0017 · Build Fission with the installed NIL SDK

Accepted for the hosted Linux build on 2026-12-28.

## Problem

[NIL Framework 7666887](https://github.com/exec-software/exec-nilf/tree/76668871ca2a4da85434397f6640cb777ea52cdb)
pins 21 source repositories. A checkout contains searchable directories
named `nilbuild`, `nilcompiler` and `nilinterpreter`. On Linux they pass
an execute permission check even though none can be run. Fission could
report the host as ready and then fail to build. The desktop also assumed
a separate display runtime checkout under the old repository name.

## Decision

Consume the installed SDK as a unit. Require executable files for the
tools and check for the installed standard library prelude. Honor an
explicit `NIL_SDK` without falling back to another version. Leave the
source repositories and their commit selections under the control of
the framework.

The current project driver bundles the VM executable by default. Older
drivers with the same version string emit loose bytecode and reject
`--no-bundle`. Request that switch when the driver advertises it. Check
the reported artifact before copying it under the build lock, so an old
`fission.nil` beside a newly built executable can never supply guest rules.
Keep the strict-bounds interpreter and private copy for each session.

Use the same SDK for the planner, workers and desktop. An explicit
`NIL_DISPLAY_RUNTIME` can still select a separate display build. Prefer
the current `exec-nilf-display` sibling and accept the previous directory
name. Stage the display and runtime license files from the same roots
that compiled the window.

## Tradeoffs

The inexpensive host check validates layout, not tool compatibility.
Building and running each component tests the combination. Older SDKs
that lack display support require a separate runtime. A packaged desktop
continues to work without the framework, compiler or submodules installed.

## Verification

Run the toolchain tests with source-shaped directories, a partial SDK,
a published SDK link and an invalid explicit override. Build the SDK
with the framework's pinned submodules checked out. Run the Ny and
Python suites, build the Linux package, check the actual license files
and exercise a guest on a private display without SDK variables. Also
build the desk with the separate runtime override.
