# Working on Fission

Start with the [build and preview commands](readme.md) and the
[roadmap](docs/roadmap.md). Fission is intended to ship as a Reliquary,
the signed package format used by Anomalous. The current NILData declaration
describes a hosted preview. It carries no executable authority or signature.

## Project files

- [Djinn project](djinn.fission.nildata) records the Execute version,
  languages, layout and audit settings. Pass it explicitly to Djinn audit.
- [NIL project](nil.project.nildata) builds [the CLI](code/main.ny).
  Both the CLI and the Dimension preview import [the host module](code/fission.ny).
- [Fission package](code/fission.nildata) publishes the preview interface.
  Keep its version in sync with [version](version) and the Djinn project.

## Starter provenance

This repository began with a fresh history from the local
[Execute starter at 1ed2adb](https://github.com/exec-software/exec/tree/1ed2adb1c21b08cadb926c6952a52a10a41f5294).
The inherited [standards](.execute/djinn-hoard/standards/readme.md)
and [agent guide](docs/agents.md) describe the shared tools. The starter's
[own roadmap](https://github.com/exec-software/exec/blob/1ed2adb1c21b08cadb926c6952a52a10a41f5294/docs/roadmap.md)
belongs to Djinn.

This revision of Djinn can return success after a compiler error because
its build command continues into a separate audit. Use the NIL SDK commands
in the README for reliable exit codes. The audit command also defaults to
the starter's filename, so keep `--config djinn.fission.nildata` in the
command. Setup verifies the named project without creating another manifest.

Keep local guest disks, snapshots, keys and debug captures out of the
repository. Use `guests/` for local guest data and `.execute/djinn-void/`
for disposable build output.
