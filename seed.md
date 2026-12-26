# Developing Fission

Follow the [host setup](readme.md) first. Run these checks from the project
root with `NIL_SDK` set. GNU binutils supplies the assembler and linker for
the disposable BIOS guest in the integration tests.

```sh
.execute/djinn.an inspect
.execute/djinn.an audit --config djinn.fission.nildata
"$NIL_SDK/nilbuild" check --project nil.project.nildata --sdk "$NIL_SDK"
"$NIL_SDK/nilbuild" test --project nil.project.nildata --sdk "$NIL_SDK"
python3 -I -B -m unittest discover -s tests -v
```

Check the test summary for skips. The live tests require the SDK, QEMU,
`as` and `ld`. They assemble [a one-sector guest](tests/guest.s) and boot
it under TCG. Its serial marker follows a successful BIOS disk write.
The tests compare the complete base disk before and after, check state
transitions and verify cleanup on timeout and input closure.

## Check the application kit

The optional [Anomalous Dimension](https://github.com/exec-software/exec-anomalous-dimension)
development kit needs its `dimension` tool and `anomalous.application`
preview. The standalone VM workflow works without it. With the kit
checked out beside Fission, run the following.

```sh
kit=../exec-anomalous-dimension
"$kit/dimension" reactor code/fission.nildata
"$kit/dimension" build code/preview.ny .execute/djinn-void/preview.nil anomalous.application
"$NIL_SDK/nilinterpreter" --no-ai --strict-bounds .execute/djinn-void/preview.nil
```

The [preview](code/preview.ny) verifies discovery, requested capabilities
and the rejection of caller-supplied guest overrides. It binds the public
host summary only. With a kit that includes `anomalous.admission` and the
Fission integration test, also run the hosted approval checks.

```sh
FISSION_ROOT="$PWD" bash "$kit/code/tests/fission.sh"
```

These checks use a simulated caller and guest. They grant no access to
a live VM. The host must authenticate callers and authorize each action.

## Build the Lambda window

The optional desktop uses Linux, Bash, jq and a graphical session with
Wayland or X11. Start with the same flat SDK as the CLI. The build reads
four trusted development trees. Their default locations are siblings of
this repository. Set the overrides to absolute checkout directories when
using another layout.

| Override | Sibling directory | Required contents |
| --- | --- | --- |
| `DIMENSION_ROOT` | `exec-anomalous-dimension` | `dimension`, `anomalous.admission`, `anomalous.application` and the Lambda bridge |
| `LAMBDA_ROOT` | `exec-lambda` | Lattice, surface, host and Linux display sources |
| `NIL_DISPLAY_ROOT` | `exec-nil-framework-display` | Matrix sources and `build/linux-nested.so` from `make` |
| `NIL_DISPLAY_RUNTIME` | `exec-nil-framework-display-runtime` | Built NIL Framework with `display.v1`, `build/bin` tools and `nilstd/src` |

Use the [Dimension development SDK](https://github.com/exec-software/exec-anomalous-dimension/tree/4ca4c77f8bcdeab0381916f757aea0fcf575e950)
at `4ca4c77` on `sdk/dimension-v1-rc.1`. Both APIs are missing from
main at `23067ac`. The flat SDK alone lacks the display intrinsics. The tested
[NIL Display](https://github.com/exec-software/exec-nil-framework-display)
revision was `f3a00b5` with its matching framework `2ec6407`. Use a
[Lambda](https://github.com/exec-software/exec-lambda) development tree
with the Linux surface, tested with `e134631`.

```sh
./fission desk /path/to/an/offline.img
# To inspect the compiled controller separately, use a new empty directory.
out=$(mktemp -d)
bash code/desk-build.sh "$out"
```

The launcher builds in a private directory and prefers the native Ny
executable. A bundled NIL VM entry also runs with the same display provider.
The flat SDK builds the separate admission worker. Start one worker per
decision so interpreter allocations do not accumulate between requests.
The one-use grant stays inside that worker through consumption or revocation.
Keep the issued result in one typed function scope. Wrapping the class
inside `Option<admission_result>` failed validation on three newer NIL VMs.
The direct version passed issue, consume and replay across all 16 pairings
of compilers and interpreters from `167ae3a`, `d4441ae`, `dfd0800` and
`ac6f1bf`. The worker uses the interpreter for bounded file reads and
byte conversion. Native lowering of `text.from_bytes` failed on `d4441ae`.

### Exercise a real approval

Install Xvfb, xauth and xdotool for the optional display test. Set
`XVFB` to the executable if it is outside `PATH`. The test creates its
own X server, QEMU child and writable BIOS fixture. It checks a forged
approval, pause, an approved status read, denied and approved resume,
a fresh status after each decision, shutdown and base disk integrity.

```sh
tests/desk-smoke.sh
# Or use a trusted offline image in place of the fixture.
tests/desk-smoke.sh /path/to/an/offline.img
```

The [boundary tests](tests/test_desk.py) check stale frames, disconnects
and changes while the planner is running. The
[admission tests](tests/test_admission.py) exercise the real worker,
including replay and a changed declaration. They skip if the development
kit or SDK is absent. The operator chooses media and owns the display.
An inherited pipe represents one caller for this prototype. See the
[trust boundary](docs/adr/0007-guest-controls-and-approval.md).

## Source map

- [Ny core](code/fission.ny) owns profile selection, resource bounds and
  legal transitions. [The entry point](code/main.ny) serializes decisions.
- [The launcher](fission) builds one planner snapshot per session.
  [Media](code/media.py) pins the file and selects fixed devices.
  [The provider](code/provider.py) owns the child and its private
  [QMP connection](code/monitor.py).
- [The Lambda entry](code/desk.ny) paints the [checked layout](code/desk-layout.ny).
  [The Linux controller](code/desk.py) separates proposals from decisions.
  [Admission transport](code/admission.py) keeps the
  [Ny worker](code/approval.ny) private.
- [NIL project](nil.project.nildata) names the compiler entry point.
  Keep [the package](code/fission.nildata), [Djinn project](djinn.fission.nildata)
  and [version](version) in sync. Keep guest data and screenshots outside Git.

## Starter provenance

Fission started from [Execute 1ed2adb](https://github.com/exec-software/exec/tree/1ed2adb1c21b08cadb926c6952a52a10a41f5294).
The [standards](.execute/djinn-hoard/standards/readme.md) and
[agent guide](docs/agents.md) describe the inherited tools. That revision
of Djinn can return success after a compiler failure because its build
command continues into a separate audit. Use the direct SDK checks above
for reliable exit codes. Pass the project filename explicitly to audit.
Review any integrity changes against the Git diff.
