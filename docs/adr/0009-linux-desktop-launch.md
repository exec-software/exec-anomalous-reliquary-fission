# 0009 · Review a pinned image before starting a packaged desktop session

Accepted for the hosted development build on 2026-12-26.

## Decision

`fission open [IMAGE]` opens a graphical setup window. With no image the
operator first chooses one local file through the host's GTK picker.
The Linux host opens and checks the medium once. It keeps that descriptor
until the session ends. The setup screen receives a display label, file
size, hardware availability and a plan. Only a person in that window can
confirm startup. Neither the assistant nor a request pipe participates in
setup. A file association alone cannot start a guest.

The setup response contains a fixed set of machine settings. Ny plans
the final resources again for the same pinned medium. The host starts
one QEMU child paused. The Lambda controller must render its first frame
and obtain fresh Dimension permission before execution begins. The
existing direct `desk IMAGE` command retains its explicit startup behavior.

## Distribution

Stage a new Linux prefix with a command in `bin`, private files in
`lib/fission`, and a desktop entry, scalable icon and license notices in
`share`. Build the Ny planner, Dimension worker and Lambda controller
ahead of time. A packaged session uses only those executables and its
own display provider. A missing component fails the launch. Source
builds retain the interpreter for SDKs that predate native worker support.

No guest, model, authorization, request or build tool belongs in the
package. Python and system libraries are still host dependencies. This
prefix is a Linux development artifact. Publishing a signed Reliquary or
registering a module with the installed Lambda host needs separate work.
