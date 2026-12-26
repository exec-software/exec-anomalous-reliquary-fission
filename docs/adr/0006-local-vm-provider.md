# 0006 · Run disposable guests through a local Linux provider

Accepted for the hosted development build on 2026-12-25.

## Decision

Fission uses QEMU as its first x86-64 backend. A trusted local operator
selects one offline file when starting a foreground session. The launcher
owns exactly one child, with no attach-by-PID operation or network listener.
Each session has private QMP pipes, a separate serial channel and private
temporary storage. QEMU starts paused so the host can confirm its monitor
and accelerator before guest execution.

Ny owns media profiles, resource limits and legal state changes. The
Dimension SDK used for the first build lacks asynchronous child handles
and local socket pairs. A Linux adapter uses Python's standard library for
descriptor pinning, process supervision, QMP framing and cleanup. The
provider checks the profile against the inspected format and maps a closed
set of operations to QMP. It never accepts arbitrary QMP or QEMU arguments.

The host reads state before requesting a transition and checks it again
afterward. It confirms shutdown by reaping the child. On failure it
terminates only its own child. The normal completion path discards disk
overlays. QEMU's process sandbox remains enabled for headless and GTK runs.

## Application boundary

Public host information needs no guest rights. The package declares
`fission.vm.status.read` for private state and separate `fission.vm.start`,
`fission.vm.pause`, `fission.vm.resume` and `fission.vm.shutdown` requirements.
These are proposed application requirements. The declaration cannot select
a file, identify its caller or grant itself a capability.

The hosted Dimension checks use test identities. Before connecting them
to live sessions, the host must bind the authenticated principal, session,
guest identity and generation, verify the exact action and consume a fresh
approval at dispatch. A replaced target, replayed approval or revoked grant
must leave guest state unchanged. The terminal is already trusted and is
not an assistant transport.

## Consequences

This approach exercises real guests without modifying the kernel, the active
desktop or the source disk. It depends on Linux, QEMU and a writable scratch
area. No installation persists. The native Anomalous provider, production
admission and signed Reliquary remain separate milestones.
