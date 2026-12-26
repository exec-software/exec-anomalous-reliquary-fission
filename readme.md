# Fission

Fission runs disposable x86-64 virtual machines for
[Anomalous](https://github.com/exec-software/exec-anomalous) development.
Boot an image, pause and resume the guest, capture its display, then
discard the session. **Guest writes disappear when the session ends.**

This pre-alpha runs on Linux. Ny chooses the machine profile and checks
each state transition. A Python host adapter drives QEMU with KVM or
software emulation. The [Dimension application](code/fission.nildata)
describes controls for a future Anomalous host. Today, only the local
operator can use the provider through the foreground launcher.

## Start a guest

Use an x86-64 Linux host with Python 3.10+, QEMU system x86-64 with
seccomp, and a [NIL Framework](https://github.com/exec-software/exec-nil-framework)
SDK. Set `NIL_SDK` to the directory containing `nilbuild`, `nilcompiler`,
`nilinterpreter`, `niltest` and `nilstd`. The launcher also recognizes a
local SDK under `.execute/djinn-runtime/nil-sdk/bin` or on `PATH`.

```sh
./setup.sh
./fission status
./fission inspect /path/to/live.iso
./fission run /path/to/live.iso --window --memory 1024 --cpus 2
```

Keep the terminal open. With `--window`, use the GTK window to interact
with the guest and the terminal to control the VM. Omit the flag for a
headless session. Type one command per line.

| Command | Effect |
| --- | --- |
| `status` | Read the current state from QEMU. |
| `pause` | Suspend a running guest. |
| `resume` | Continue a paused guest. |
| `screen` | Save a frame to the new PNG path selected with `--capture` at launch. |
| `shutdown` | End the VM immediately and discard its temporary disk. |

Closing standard input also ends the session. Save any work you need
elsewhere first. The launcher provides no persistent installation disk.

## Choose media

Use trusted, offline files. Fission inspects the headers instead of
relying on file extensions. The profile names describe device layouts.
They do not identify the operating system inside an image.

| Medium | Profile | Default memory | CPUs |
| --- | --- | ---: | ---: |
| BIOS raw disk with a boot signature | Anomalous, Q35 | 256 MiB | 1 |
| Standalone qcow2 base | Lambda, virtio disk and graphics | 2048 MiB | 2 |
| ISO 9660 with a BIOS El Torito default entry | Read-only CD, Q35 | 512 MiB | 1 |

Memory ranges from 64 to 4096 MiB and CPU count from 1 to 4.
`--accel auto` prefers KVM when accessible. Use `--accel tcg` to test
software emulation. An explicit `--accel kvm` fails if KVM is unavailable.

No guest network, shared folders or monitor listener are configured.
Fission rejects devices, final-component symlinks, backing chains and
unsupported qcow2 features. Use a standalone base such as `system.qcow2`,
never an active desktop disk. Another writer could change a file in place.
The temporary overlay has a 2 GiB file limit. This developer build is
unsuitable for hostile images or multi-tenant hosting.

## Verify a boot

```sh
mkdir -p captures
./fission --json verify ../exec-anomalous/build/anomalous.img \
  --expect-event bootstrap_shell.ready --timeout 15 --capture captures/shell.png
```

`verify` observes a running guest, pauses it, optionally saves a frame,
resumes it and waits for QEMU to exit. Without `--expect-event`, it tests
the VM lifecycle only. A serial event is a guest report, not an attestation.
For graphical guests, allow time to boot with `--settle 15` and examine
the capture. Each capture requires a new filename.

The global `--json` flag emits one JSON object per observation. A refused
interactive command reports `refused` and leaves the session available.
Use a trusted local terminal or test harness. Do not forward untrusted
input to the launcher.

See [development and tests](seed.md), [host design](docs/adr/0006-local-vm-provider.md)
and [roadmap](docs/roadmap.md).

[MIT license](license) · [Notices](notice.md)
