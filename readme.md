# Fission

Fission defines how [Anomalous](https://github.com/exec-software/exec-anomalous)
applications can check whether a host is ready to run virtual machines. A Ny
command-line tool and a headless application interface share one
[status function](code/fission.ny).

The current build returns a fixed **unavailable** status. You can build the
CLI, test its response, and inspect the application contract on Linux. Guest
startup, shutdown, and assistant control are on the [roadmap](docs/roadmap.md).

## Run the status check

Use x86-64 Linux and a [NIL Framework SDK](https://github.com/exec-software/exec-nil-framework).
Set `NIL_SDK` to the directory containing `nilbuild`, `nilcompiler`,
`nilinterpreter`, `niltest`, and `nilstd/`. You can run the check without a guest image or
a hypervisor.

```sh
git clone https://github.com/exec-software/exec-anomalous-reliquary-fission.git
cd exec-anomalous-reliquary-fission
./setup.sh
"$NIL_SDK/nilbuild" run --project nil.project.nildata --sdk "$NIL_SDK"
```

The command builds [the CLI](code/main.ny) under
`.execute/djinn-void/build/` and ends with this line.

```text
Fission: VM hosting is unavailable in this build.
```

A successful exit means that the status query completed. The result is the
same on machines with and without hardware virtualization.

## Verify the build

Djinn checks the repository layout and audits the project. The NIL SDK checks
the source and runs the test that verifies the status message.

```sh
.execute/djinn.an inspect
.execute/djinn.an audit --config djinn.fission.nildata
"$NIL_SDK/nilbuild" check --project nil.project.nildata --sdk "$NIL_SDK"
"$NIL_SDK/nilbuild" test --project nil.project.nildata --sdk "$NIL_SDK"
```

## Application interface

The [package declaration](code/fission.nildata) exposes the read-only
`status` operation on `org.anomalous.fission.host`. It takes no arguments,
requires no grants, and returns a string. The [Ny preview](code/preview.ny)
checks the invocation plan against those constraints before calling the same
function as the CLI.

The optional preview requires a development checkout of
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

## Project information

[Development notes](seed.md) · [Execute standards](.execute/djinn-hoard/standards/readme.md) · [MIT License](license) · [Notices](notice.md)
