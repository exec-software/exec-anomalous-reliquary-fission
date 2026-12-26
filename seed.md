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

## Source map

- [Ny core](code/fission.ny) owns profile selection, resource bounds and
  legal transitions. [The entry point](code/main.ny) serializes decisions.
- [The launcher](fission) builds one planner snapshot per session.
  [Media](code/media.py) pins the file and selects fixed devices.
  [The provider](code/provider.py) owns the child and its private
  [QMP connection](code/monitor.py).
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
