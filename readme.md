# Fission

Fission runs disposable x86-64 virtual machines for
[Anomalous](https://github.com/exec-software/exec-anomalous) development.
Boot an image, pause and resume the guest, capture its display, then
discard the session. **Guest writes disappear when the session ends.**

This pre-alpha runs on Linux. Ny chooses the machine profile and checks
each state transition. A Python host adapter drives QEMU with KVM or
software emulation. The optional Ny desktop uses the
[Dimension application](code/fission.nildata) to lay out Lambda controls
and check one-use approvals for a single guest.

[Support Execute Software on Ko-fi](https://ko-fi.com/execsoftware)

## Open a virtual machine

On an x86-64 Linux desktop, launch **Fission** from an unpacked
[desktop build](seed.md#stage-the-linux-application) or run
`./fission open` in a configured development checkout.

1. Pick a trusted, offline BIOS image. You can also pass the file directly
   with `fission open IMAGE`. Fission checks the file and shows the settings
   before starting QEMU.
2. Adjust memory, processors, hardware acceleration and the guest console.
   **Change image** opens the picker again. Dismissing it keeps your
   previous selection and settings. **Esc** in setup exits without a VM.
3. Choose **Start guest**. The controls open in a Lambda window. The
   separate guest console is on by default. Press **P** in the controls
   to pause or resume, then **Q** and **Discard** to finish.

Setup keys are **M/N** for more or less memory, **C/X** to add or remove
a CPU, **A** for KVM or TCG when hardware acceleration is available, **V**
for the console, **T** for the theme, **O** to change the image and **S**
to start. The file chooser's Enter key cannot start a guest. The theme
carries over to the controls for that session.

## Host requirements

Use an x86-64 Linux host with Python 3.10+ and QEMU system x86-64 with
seccomp. The packaged desktop targets Ubuntu 24.04-class hosts with Bash,
GTK support for QEMU, Zenity, SDL 2.26+, Pango, Cairo, GLib, libstdc++
and a Wayland or X11 session. The package includes native Ny executables
for the planner, approvals and display. No compiler or NIL interpreter
is required to run it. It includes no guest images or model weights.

For a source checkout, add a
[NIL Framework](https://github.com/exec-software/exec-nil-framework)
SDK. Set `NIL_SDK` to the directory containing `nilbuild`, `nilcompiler`,
`nilinterpreter`, `niltest` and `nilstd`. The launcher also recognizes a
local SDK under `.execute/djinn-runtime/nil-sdk/bin` or on `PATH`.

## Check the host

The [Ny command-line tool](code/main.ny) and the headless Dimension
interface share one [status function](code/fission.ny). It describes
what this build supports. You can run it with the SDK alone, without a
guest image or hypervisor.

```sh
git clone https://github.com/exec-software/exec-anomalous-reliquary-fission.git
cd exec-anomalous-reliquary-fission
# For the development build while pull request 1 is open
git switch feature/first-guest
./setup.sh
"$NIL_SDK/nilbuild" run --project nil.project.nildata --sdk "$NIL_SDK"
```

The last line is the same on machines with and without hardware virtualization.

```text
Fission supports local, disposable x86-64 sessions. Use fission status to check the Linux host.
```

Use `./fission --json status` to check the local SDK, QEMU executable and
access to KVM. In a staged build, `bin/fission --json status` runs a
native planner check and reports `native_planner` alongside `nil_sdk=false`.
Software emulation remains available without KVM.

## Start a guest

```sh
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

## Manage a guest in Lambda

Use the [desktop development setup](seed.md#build-the-lambda-window) or
the packaged `bin/fission`. The direct `desk` command starts the chosen
guest immediately. Use `open` for the setup screen. The terminal commands
above still work with the flat SDK alone.

```sh
./fission desk /path/to/live.iso --window
```

The Lambda window shows the guest profile, observed state, resources and
session controls. `--window` adds a separate GTK guest console. Omit it
to keep just the controls. Press **P** to pause or resume and **T** to
switch themes. **Q** or closing the control window asks you to confirm
discarding the guest. **Esc** cancels the prompt. Interrupting the launcher
or terminating the guest console can still end a disposable session.

### Ask Fission with an offline model

This optional input turns one short English request into a proposed guest
action. It uses an existing local model. Fission does not download weights
or contact a service. See [the tested setup](seed.md#test-the-offline-assistant)
for the required runtime and sandbox.

```sh
export FISSION_LLAMA=/path/to/llama-completion
./fission open --assistant /path/to/Qwen3-0.6B-Q8_0.gguf
# Or boot a known image directly
./fission desk /path/to/live.iso --assistant /path/to/Qwen3-0.6B-Q8_0.gguf --window
```

1. Click the **Ask Fission** field or press **/**. Type a request such as
   “Please pause this guest” and press **Enter**.
2. Check what the model proposed, which guest it affects and what will
   happen. The model can misunderstand a request. Press **Esc** or click
   **Deny** if the proposal is wrong.
3. Click **Allow once** to perform that one action. A proposal expires
   after 30 seconds. A shutdown immediately discards the session.

The four actions are pause, resume, status and shutdown. Status appears
only in your window. The classifier receives your words and fixed examples.
It has no access to the console, guest disk, status or controls. **Esc**
also cancels a pending model run. The text field currently supports up to
96 characters using Latin letters, digits, spaces and basic punctuation.

### Review requests from another local program

Requests are off by default. A trusted local harness can open
`./fission --json desk IMAGE --requests` with an anonymous stdin pipe.
Keep the writer open, send one ASCII line ending in LF and wait for the
receipt before sending another. The accepted lines are `status`, `pause`,
`resume` and `shutdown`. The caller cannot boot a guest or select a target.

Every request, including a status read, needs a new **Allow once** click.
The question names the guest, generation and effect. **Deny**, **Esc** or
30 seconds without approval leaves the guest alone. Disconnecting cancels
the outstanding request and keeps the operator window open.

| Example receipt | Meaning |
| --- | --- |
| `{"event":"completed","action":"pause"}` | QEMU confirmed the pause. |
| `{"event":"completed","action":"status","state":"paused"}` | The operator approved sharing the current state. |
| `{"event":"denied"}` | The request was refused without sharing state. |

Choose either `--requests` or `--assistant`. Both are off by default.
Fission distinguishes the local caller from the operator but cannot yet
authenticate a person or model through Anomalous.
Keep the display, launcher and media selection under operator control.
Never connect an untrusted caller to the unrestricted `run` command.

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
input to the terminal command loop.

## Verify the build

Djinn checks the repository layout and audits the project. The NIL SDK checks
the planner and runs its resource and state transition tests.

```sh
.execute/djinn.an inspect
.execute/djinn.an audit --config djinn.fission.nildata
"$NIL_SDK/nilbuild" check --project nil.project.nildata --sdk "$NIL_SDK"
"$NIL_SDK/nilbuild" test --project nil.project.nildata --sdk "$NIL_SDK"
```

## Application interface

The [package declaration](code/fission.nildata) exposes a public read-only
`status` operation on `org.anomalous.fission.host`. It takes no arguments,
requires no grants, and returns a string. The [Ny preview](code/preview.ny)
checks the invocation plan against those constraints before calling the same
function as the CLI. Private guest status and lifecycle actions have
separate requirements. The preview validates their plans without
touching a guest.

The optional preview requires a compatible checkout of
[Anomalous Dimension](https://github.com/exec-software/exec-anomalous-dimension)
that includes both the `dimension` command and `anomalous.application`.
If either is missing, the standalone build and tests above still work.
With that checkout beside Fission, run the following from Fission’s root.

```sh
kit=../exec-anomalous-dimension/dimension
"$kit" reactor code/fission.nildata vm
"$kit" build code/preview.ny .execute/djinn-void/preview.nil anomalous.application
"$NIL_SDK/nilinterpreter" --no-ai --strict-bounds .execute/djinn-void/preview.nil
```

The first command finds the host by keyword. The preview then prints the
status locally without booting Anomalous.

For the desktop build, admission tests and live guest checks, see the
[development notes](seed.md). The [host design](docs/adr/0006-local-vm-provider.md)
and [approval design](docs/adr/0007-guest-controls-and-approval.md) explain
the current limits. See the [roadmap](docs/roadmap.md) for release work.

## Project information

[Development notes](seed.md) · [Execute standards](.execute/djinn-hoard/standards/readme.md) · [Contributors](contributors.md) · [MIT License](license) · [Notices](notice.md)
