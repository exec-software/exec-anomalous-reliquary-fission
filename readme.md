# Fission

Fission is a virtual machine host in development for
[Anomalous](https://github.com/exec-software/exec-anomalous). The goal is
to let a person and an embedded assistant inspect and operate the same
guests through the Anomalous application kit, with the host checking
permission for each action.

**The first build is a Ny scaffold.** It answers one read-only question
about whether hosting is available. It cannot start a guest or connect
to an assistant.

## Run the starter

On x86-64 Linux, set `NIL_SDK` to the directory containing `nilbuild`,
`nilcompiler`, `nilinterpreter`, `niltest` and `nilstd` from the
[NIL Framework](https://github.com/exec-software/exec-nil-framework).
Run these commands from the repository root.

```sh
./setup.sh
.execute/djinn.an inspect
.execute/djinn.an audit --config djinn.fission.nildata
"$NIL_SDK/nilbuild" check --project nil.project.nildata --sdk "$NIL_SDK"
"$NIL_SDK/nilbuild" test --project nil.project.nildata --sdk "$NIL_SDK"
"$NIL_SDK/nilbuild" run --project nil.project.nildata --sdk "$NIL_SDK"
```

The last command builds the program and prints
`Fission: VM hosting is unavailable in this build.`
Build output stays in `.execute/djinn-void/build/`.

## Try the application kit preview

The [package declaration](code/fission.nildata) exposes a headless
`org.anomalous.fission.host` module. Its only verb, `status`, takes no
arguments, requires no grants and returns text.

This optional check needs a development checkout of
[Anomalous Dimension](https://github.com/exec-software/exec-anomalous-dimension)
with the `dimension` CLI and `anomalous.application` preview. The standalone
build above works without the kit. With the two repositories side by side,
run the following from Fission's root.

```sh
kit=../exec-anomalous-dimension/dimension
"$kit" reactor code/fission.nildata vm
"$kit" build code/preview.ny .execute/djinn-void/preview.nil anomalous.application
"$NIL_SDK/nilinterpreter" --no-ai --strict-bounds .execute/djinn-void/preview.nil
```

Reactor finds the host module. The [preview](code/preview.ny) checks the
invocation plan and calls the same [status function](code/fission.ny)
as the command line. It runs locally without an Anomalous kernel.

See the [roadmap](docs/roadmap.md) for remaining work and the
[project notes](seed.md) for the template revision and tooling details.

[MIT license](license) · [Notices](notice.md)
