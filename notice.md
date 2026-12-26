# Fission

Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.

Fission and the bundled Execute tools are distributed under the [MIT
License](license). The developer tools in `.execute/` come from the
[Execute starter](https://github.com/exec-software/exec/tree/1ed2adb1c21b08cadb926c6952a52a10a41f5294).

## Djinn

Djinn's project and package model draws on Nora, Execute Software's CMake
project layer. Djinn uses the NIL Framework (Ny, Matrix and Goblin) and
Enigma. These are Execute Software projects.

The Linux desktop package links Ny code from NIL Framework, Anomalous
Dimension, Lambda and NIL Display. It includes the nested display provider.
The build copies their MIT license texts to `share/licenses/fission`.
Python, QEMU, GTK, Zenity and graphics libraries come from the host.
This repository includes no guest operating system, VM image or model.
