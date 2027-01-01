# Developing Fission

Follow the [host setup](readme.md) first. Run these checks from the project
root with `NIL_SDK` set. GNU binutils supplies the assembler and linker for
the disposable BIOS and UEFI guests in the integration tests.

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

### Verify guest reports

```sh
python3 -I -B -m unittest discover -s tests -p test_guest_reports.py -v
python3 -I -B -m unittest discover -s tests -p test_session.py -v
python3 -I -B -m unittest discover -s tests -p test_desk.py -k guest_report -v
FISSION_TEST_REPORTS=1 tests/desk-smoke.sh
```

The TCG tests replace the fixture's serial message with a short sequence
of schema 1 records. A halt before the requested event, or after an early
event during `verify --settle`, must fail without a capture. The outer
test deadline is shorter than the guest timeout. A contained test fault
can precede readiness. Run the graphical check with the
[Lambda prerequisites](#build-the-lambda-window) and a private Xvfb.

For a real guest, check `bootstrap_shell.ready` for the shell and
`workspace_service.frame_presented` for the first Workspace frame. Repeat
with `--accel tcg` and `--accel kvm` where available. A local platform
probe reported `boot.ready` before a fatal vector 13 on KVM. The same
bytes reached the shell on TCG. A clean standard build reached the shell
on both. Keep the exact image and accelerator with any reproduction.

### Verify firmware selection

The [UEFI fixture](tests/uefi_fixture.py) builds a small x86-64 EFI
application with GNU ld's `i386pep` target and places it on a FAT12
volume in a raw disk or ISO. It uses no downloaded image. The dual
disc's default entry emits `bios.ready`. Its EFI section emits
`boot.ready`. Treat these as different boot proofs. Reaching the
QEMU running state alone cannot distinguish them.

```sh
python3 -I -B -m unittest discover -s tests -p test_iso_firmware.py
python3 -I -B -m unittest discover -s tests -p 'test_firmware*.py'
FISSION_TEST_KVM=1 python3 -I -B -m unittest discover -s tests -p test_firmware_session.py
FISSION_TEST_FIRMWARE=1 tests/desk-smoke.sh
```

Live boots require the standard x86-64 OVMF 4 MiB pair. TCG is the
default. The KVM option repeats the checks with hardware acceleration.
Use `FISSION_LAUNCHER` for a packaged build. The private X11 setup
test exercises keyboard selection, pointer selection, single-mode
media and cancellation before launch. See [ADR 0036](docs/adr/0036-uefi-boot.md).

### Verify saved UEFI settings

Run `python3 -I -B -m unittest discover -s tests -p test_saved_variables.py`
for machine file checks, cancellation, library refresh and snapshot
recovery. The live firmware tests above also use the `variables=True`
fixture. Its EFI application writes and immediately reads back a private
nonvolatile value before emitting `vars.created`. Only finding the value
at entry emits `vars.found`. Run each boot in a separate QEMU process.

An installer test must start with a bootable disk and an existing store.
OVMF booted the disk despite `-boot order=c,once=d` in that case. Giving
only the CD a boot index let it start but could leave the next disk boot
at the firmware shell. Verify both ranks with a CD that emits `boot.ready`
and a disk that emits `vars.found` after the CD is detached.
See [ADR 0037](docs/adr/0037-saved-uefi-variables.md).

### Verify UEFI recovery

Use a fresh machine for each restore. An EFI loader can still boot
from the fallback path even when its old store is missing. Require
`vars.found` on the first recovered boot without a firmware override.
The [guest test](tests/test_firmware_session.py) covers a snapshot,
a machine archive and an archive exported from the snapshot.

```sh
python3 -I -B -m unittest discover -s tests -p test_archive_variables.py
FISSION_TEST_KVM=1 python3 -I -B -m unittest discover -s tests -p test_firmware_session.py -k recovered_guests
FISSION_TEST_FIRMWARE=1 FISSION_TEST_ARCHIVE=1 tests/desk-smoke.sh
```

Recovery setup replies carry no firmware choice. Let the restored
machine select its own default on the next review. Retaining a BIOS
placeholder here would bypass the recovered settings on first boot.
See [ADR 0038](docs/adr/0038-uefi-recovery.md).

## Build the NIL SDK

Fission consumes one installed SDK. The [framework](https://github.com/exec-software/exec-nilf)
owns its 21 source units and their revisions. Starting in the parent of
the Fission checkout, use the [framework prerequisites](https://github.com/exec-software/exec-nilf/blob/76668871ca2a4da85434397f6640cb777ea52cdb/docs/getting-started/index.md)
including LLVM for a native build.

```sh
git clone https://github.com/exec-software/exec-nilf.git
cd exec-nilf
git checkout --detach 76668871ca2a4da85434397f6640cb777ea52cdb
git submodule update --init --recursive --jobs 6
git submodule status --recursive
CMAKE_GENERATOR=Ninja CMAKE_BUILD_PARALLEL_LEVEL=6 NIL_RUN_TESTS=OFF ./scripts/build-sdk.sh
export NIL_SDK="$PWD/sdk"
cd ../exec-anomalous-reliquary-fission
./fission --json status
```

This builds a development SDK with the framework's packaging and
validation checks. Omit `NIL_RUN_TESTS=OFF` to run the framework's full
CTest suite too. Run Fission's tests above separately. Each submodule
status line should start with a space. A minus sign marks missing source,
a plus sign marks a different commit, and `U` marks a conflict. Keep the
pinned revisions when updating an existing checkout.

The planner runs as loose bytecode with strict bounds. Newer `nilbuild`
versions default to a bundled executable. Fission requests `--no-bundle`
when available and verifies the reported path before copying the planner
into a private session directory. Old bytecode may still exist after an
SDK upgrade, so finding a file alone does not establish which build ran.

The framework root contains directories named after the tools. A source
root or the intermediate CMake binaries alone cannot supply the installed
standard library. See [ADR 0017](docs/adr/0017-modular-nil-sdk.md).

## Prove a saved disk survives restart

Use `python3 -I -B -m unittest discover -s tests -p 'test*session.py'`.
Add `qemu-img` for the qcow2 checks. The [saved guest](tests/saved_guest.s)
writes a second copy of its boot sector and reports success from inside
the guest. The [integration test](tests/test_saved_session.py) removes
the source and boots a separate QEMU process to compare those bytes.
It also builds a minimal read-only El Torito installer and boots its
installed disk without the CD. The Q35 ACPI variant writes a third copy
only when the guest acknowledges a power button event, then shuts down.

A QMP power request can succeed even when the guest ignores it. Keep the
input pipe open through a real exit. EOF would otherwise cut power and
invalidate that test. Check the third sector as well as the exit status.
The [provider tests](tests/test_persistent_provider.py) exercise the
case where the guest stays running. The [storage tests](tests/test_machine.py)
check publication races, ownership, disk geometry and failed copies.

### Verify an ISO installation on qcow2

Install `qemu-img` for blank qcow2 creation and independent inspection.
The generated BIOS installer writes only when it sees two empty sectors
on the new virtual disk. Look for `fixture.installed`, remove the CD,
then require `fixture.restored`. The second event means the disk boot
read the matching second sector. The guest also displays both outcomes.

```sh
python3 -I -B -m unittest discover -s tests -p test_install_disk.py
FISSION_TEST_KVM=1 python3 -I -B -m unittest discover -s tests -p test_saved_session.py -k qcow2
FISSION_TEST_KVM=1 python3 -I -B -m unittest discover -s tests -p test_firmware_session.py -k qcow2
FISSION_TEST_FIRMWARE=1 FISSION_TEST_SAVED=1 tests/desk-smoke.sh
```

Check the EFI order against a disk with working boot entries. Starting
with a blank disk alone would miss a firmware preference for the disk
over the CD. Use the VirtIO block device during installation and after
ejection. See [ADR 0039](docs/adr/0039-qcow2-installation.md).

Saved machines use private, pinned Linux directories. The host publishes a
complete folder with `renameat2(RENAME_NOREPLACE)`, keeps the directory
and disk locked and checks the disk again at dispatch. Raw capacity is
bounded at 256 GiB. The per-file limit allows up to 1 GiB of additional
qcow2 metadata. Ordinary overlays still have a 2 GiB file limit.
See [the disk contract](docs/adr/0010-saved-machines.md).

### Verify the development hub

```sh
python3 -I -B -m unittest discover -s tests -p test_hub.py -v
python3 -I -B -m unittest discover -s tests -p test_android.py -v
FISSION_TEST_HUB=1 FISSION_TEST_FIRMWARE=1 tests/desk-smoke.sh
```

The private display switches between Linux, Anomalous, Windows and the
full list. Verify setup selects the expected temporary media, Esc restores
the filter and no QEMU invocation occurs. Package checks also render the
hub without a display or SDK. Try the [hub commands](readme.md#open-the-development-hub)
with a separate private store, a second drive and disposable media.
Move a source during review and check refusal. Forget a missing reference
and verify the original data at the new location. Confirm the Apple rows
cannot be launched and references expose no paths in JSON.

For live checks, boot a disposable Anomalous disk, test Linux pointer
integration and take Windows Setup only as far as the language screen on
a fresh SATA target. Verify the Android property in an isolated SDK
launch, then close a fresh graphical guest. Never target an existing AVD
or a developer's working VM. See [resource limits](docs/adr/0049-workstation-resources.md),
[Android isolation](docs/adr/0050-android-emulator.md) and
[hub bindings](docs/adr/0051-development-hub.md).

### Verify Android app deployment

Use a Linux host with the [Android prerequisites](readme.md#run-a-disposable-android-device)
and the [demo build tools](tests/android-demo/readme.md). Keep build
output outside the checkout. No existing AVD or device is needed.

```sh
python3 -I -B -m unittest discover -s tests -p 'test_android*.py' -v
FISSION_TEST_HUB=1 tests/desk-smoke.sh
tests/android-deploy.sh android-36/google_apis/x86_64
```

The last command opts into a cold boot. Set `FISSION_LAUNCHER` to the
absolute path of a packaged `bin/fission` to test the relocated build.
The script builds and signs the demo in a temporary directory, rejects
a mismatched digest, then checks the application ID, digest, size,
unchanged source and empty private home after a verified start.

Also build the demo to a fresh directory and choose **Install APK** in
the hub. Cancel at the file picker and the review, then approve a fresh
selection. Replace the selected file with a different build **while
review is open** to test the sealed copy. Verify the original **Touch
test** appears. Tap **Send pulse** and confirm the count advances.
Close the emulator, check the hub returns and start a fresh device to
check isolation. A file containing only an APK header must fail at the
package manager without reporting a launch.

An ordinary Android launcher activity can lack a DEFAULT intent filter.
On API 36 a package-only activity start failed even though the launcher
was valid. Resolve MAIN and LAUNCHER inside the selected package first,
then validate and start the resulting component explicitly. Check both
the command status and the reported package. Never route shell commands
or unrestricted output through the desktop. See
[ADR 0052](docs/adr/0052-android-deployment.md).

Check required file seals as a bit mask. Some Linux configurations add
an execution seal to a new memory file. Also test closing the outer
Xephyr window before and after the worker reports a package. Reap the
private namespace before reading the result so closure neither blocks
on a live writer nor discards an already confirmed application ID.

### Verify the first boot after installation

Run `FISSION_TEST_SAVED=1 tests/desk-smoke.sh` with `qemu-img` available.
The BIOS test guest waits for Enter, then shuts itself down. At the
second setup screen only the display process should remain. A separate
`inspect` must still find the machine busy. The test removes the ISO
before clicking Start and checks the next guest's command line, new
guest tag and third disk sector. That sector is written only after the
disk boot reads both installed sectors. The operator power tests must
still exit without a second setup screen.

For a full offline installation, use a verified
[Alpine Linux Extended x86-64 ISO](https://alpinelinux.org/downloads/).
We used 3.25.1 on KVM with UEFI, an 8 GiB qcow2 disk, 2048 MiB of
memory and two CPUs. The smaller Virtual ISO lacked the bootloader
packages for an offline install.

1. In a private test folder, open the ISO, select **Save machine**,
   **QCOW2** and **UEFI**, and save the resources. Choose a new name.
2. Inside the guest, confirm that the sole writable target is the new
   empty VirtIO disk. Install in system mode from the disc packages.
   Use a unique hostname to distinguish the installed system from the
   live environment. Set a local password for any machine you keep.
3. On successful completion, reboot from inside the guest. Confirm that
   setup shows the saved disk, its UEFI settings and no attached ISO.
   At this point the operator can also take an offline snapshot.
4. Start the disk. In the guest, check the hostname and
   `df -h / /boot/efi`. We saw the root filesystem on `/dev/vda2` and
   the EFI partition on `/dev/vda1`. Shut down in the guest before
   running `qemu-img check` on the offline disk.

On a second run with a recovery ISO, QEMU closed the monitor between
the host's process poll and its status query. A broken pipe alone
does not prove that the guest shut down. Exercise this race with
`test_desk_exit.py` and the stream fallback in `test_desk.py`.

See [ADR 0040](docs/adr/0040-installer-return.md). The release tests
use generated boot sectors and never download a distribution.

### Prove offline recovery

The [snapshot tests](tests/test_snapshot.py) cover sparse disks, damaged
data, private files, concurrent access and failed publication. Compare the
staged copy with the **source** when taking a snapshot. Recording a digest
of the destination alone can accept a faulty write. On restore, compare
the staged disk against the recorded SHA-256 before publication. Hash the
entire file, including holes. A qcow2 file length can differ from the
guest-visible capacity. See [the snapshot format](docs/adr/0011-offline-snapshots.md).

The [recovery guest tests](tests/test_snapshot_session.py) use the same
sector fixture on raw and qcow2. The guest first writes its own boot sector,
then recognizes it on the next boot. Restore the pre-write snapshot after
removing the original. A fresh write followed by recognition after deleting
the snapshot proves both rollback and independence. The [desktop test](tests/snapshot_smoke.py)
checks cancellation, checksum review and recovery without a guest. Run it
with `FISSION_TEST_SNAPSHOT=1 tests/desk-smoke.sh` or as part of the package test.

### Check a removable disk transfer

Run `python3 -I -B -m unittest discover -s tests -p 'test_archive*.py'`.
The [archive tests](tests/test_archive.py) simulate non-private file
modes, unavailable quota, changed data and publication races. The
[guest tests](tests/test_archive_session.py) run the three offline commands
with only Python on PATH. They remove the source before restoring and
remove the archive before the second boot.

On a mounted exFAT volume we measured 0755 for a newly created directory
and file even with a private umask. Check the actual open descriptor
before writing any guest data. With a disposable machine, try a normal
export first, then explicitly allow a shared file. Check and restore it
on a private filesystem. Compare the restored disk to the original before
booting either. Use both a sparse raw disk and a qcow2 disk. Confirm that
a case-only change of destination name cannot replace the first backup.
See [ADR 0031](docs/adr/0031-portable-archives.md).

A single changed bit in our 16 MiB BIOS fixture's compressed stream
left the decompressed bytes identical. Test both levels independently.
The file checksum includes the header and the compressed bytes exactly
once, even if a decompressor returns part of the input for a later call.

Run `FISSION_TEST_ARCHIVE=1 tests/desk-smoke.sh` on a private display.
Set `FISSION_TEST_ARCHIVE_DIR` to a mounted directory to check actual
file modes on that drive. The [desktop test](tests/archive_smoke.py)
uses a fresh subdirectory and a generated BIOS fixture. It scripts the
file dialogs and drives the native setup window by key and pointer.
On a shared volume, a cancelled confirmation must leave the directory
empty and the next export must ask again. Test the actual Zenity question
separately. On Linux, both Enter and Escape cancelled by default.

Setup keeps the archive open across a human decision. The inflater
hashes the header recorded at selection time. Compare the file's actual
header too, even when filesystem timestamps appear unchanged. See
[ADR 0032](docs/adr/0032-desktop-archives.md).

### Browse a folder before boot

Run `FISSION_TEST_LIBRARY=1 tests/desk-smoke.sh` to drive six visible
slots across two pages of a private library. The test checks the actual
setup record after filtering and detects any accidental QEMU launch.
The [inventory tests](tests/test_library.py) also replace the selected
disk, marker and parent directory between scan and review. Check the
CLI on a recovery host without a configured SDK.

On NIL Framework `7666887`, a minimal `for line in v.rows` loop over
a `vec<text>` field silently skipped both rows in the strict VM and
emitted an undefined `__ritual_iter` call for the native assembler.
The indexed `vec_get` form visited both rows on both paths. A newer
SDK handled the two forms. When advancing the pin, check the actual
displayed selection in addition to a successful assembly.

### Verify the Linux console

```sh
python3 -I -B -m unittest discover -s tests -p test_linux_console.py -v
FISSION_TEST_LINUX_CONSOLE=1 FISSION_TEST_AGENT_KEYS=1 tests/desk-smoke.sh
```

Use the [Lambda build](#build-the-lambda-window) or set `FISSION_LAUNCHER`
to an unpacked launcher. The smoke tests require private Xvfb with GLX,
QEMU GTK and VirGL, Mesa, Python GTK 3 and Pillow with X11 support.
The [console test](tests/linux_console_smoke.py) checks the launched
processes and devices after pointer and keyboard selection. The
[agent test](tests/agent_keys_smoke.py) checks the BIOS key log in the
displayed guest pixels, including denial, all six taps and distinct
approval receipts. A successful GL launch under Xvfb may use LLVMpipe.

For an independent hardware check, use a private accelerated compositor
and a disposable Linux guest with USB HID, virtio GPU, Mesa and a
graphical session. Check the guest renderer and draw and read back a
frame. Compare guest absolute input events before and after entering,
leaving and re-entering the window without clicking. Verify that the
host can still move outside the guest and no button events were sent.

Test clipboard sharing only with synthetic text on isolated displays.
Start the guest's spice-vdagent daemon and session agent. Boot once
without sharing and verify that the agent port is absent. Enable sharing
for the next boot. Check that existing host text stays private. Copy
new multiline Unicode text larger than 2 KiB in both directions, then
copy again. Compare complete contents and verify PRIMARY selections and
the CLI transcript separately. See [ADR 0048](docs/adr/0048-linux-clipboard.md).

### Verify library attachment

```sh
python3 -I -B -m unittest discover -s tests -p 'test_library*.py' -v
FISSION_TEST_LIBRARY_ATTACH=1 FISSION_TEST_ISO_LIBRARY=1 tests/desk-smoke.sh
```

Use the [Lambda build](#build-the-lambda-window) and Pillow with X11
support. To exercise an unpacked build, set `FISSION_LAUNCHER` to its
launcher. The private display test creates a saved machine and a disc
with a different boot sector. It cancels the disc search, checks setup
edits, attaches and ejects by pointer and key, returns to the original
machine search and starts with an explicit disc selection. The guest
must show the disc's VGA stripes on TCG. Compare both original files.
The host tests cover a renamed or edited ISO, a withdrawn registration,
the external picker and a reply for the wrong kind of library window.
Adding enough items to exceed the folder limit during a refresh must
return to the locked setup with edits intact. Retry after clearing space
in the list and verify that choosing a disc still requires Start.

### Verify library search

```sh
python3 -I -B -m unittest discover -s tests -p test_library_window.py -v
FISSION_TEST_LIBRARY_SEARCH=1 tests/desk-smoke.sh
```

Use the [Lambda build](#build-the-lambda-window) or set `FISSION_LAUNCHER`
to a relocated launcher. On a private display, the test types a name
containing shortcut letters and numbers with the pointer held over a row.
It checks the second page of matching ISOs, refreshes and opens the last
disc in setup. Returning, editing to zero matches, using Backspace and
clearing the search must all select the expected discs without a boot.
The host tests cover collisions, unavailable rows and malformed replies.

### Verify the ISO library

```sh
python3 -I -B -m unittest discover -s tests -p 'test_library*.py' -v
python3 -I -B -m unittest discover -s tests -p test_startup.py -k library -v
FISSION_TEST_ISO_LIBRARY=1 tests/desk-smoke.sh
```

Use the [Lambda build](#build-the-lambda-window) and Pillow with X11
support for the last command. Set `FISSION_LAUNCHER` to the unpacked
launcher to test a relocated build. The private display check creates
its own discs. It selects the ISOs tab by key and pointer, checks an
unavailable item, cancels dual-firmware setup, then starts a BIOS disc
on TCG and looks for its VGA bands. The QEMU launch count must be one.

For real media, compare `./fission --json library FOLDER` with
`./fission --json inspect IMAGE` for each trusted disc. A hybrid ISO
can have a hard disk signature as well as an optical boot catalogue.
The catalogue takes precedence. Keep the ISO file size separate from
the capacity of a new installation disk.

### Verify folder storage

```sh
python3 -I -B -m unittest discover -s tests -p 'test_storage*.py'
FISSION_TEST_STORAGE=1 tests/desk-smoke.sh
```

[Folder storage](code/storage.py) reads descriptor capacities and checks
them against raw file lengths or qcow2 virtual sizes. A running guest
already holds its disk lock, so a second exclusive open would prevent
the operator from measuring the folder. Reading just the fixed geometry
also avoids interpreting a live qcow2 dirty flag as a change in capacity.
This is accounting only. The provider still validates a disk before use.

Lock the destination directory through publication. A replaceable
`.fission-quota` inode cannot serialize updates across its own replacement.
Unmetered copies hold a shared lock so enabling the first limit cannot
race them. Metered copies re-read the limit after taking the exclusive
lock. Release it before yielding a machine. The [boundary tests](tests/test_storage.py)
exercise a second request during publication and a concurrent change
while the operator reviews the totals.

Keep both displays from rounding capacity up to the next disk size.
An Anomalous disk of 16 MiB plus 14 GiB of other disks under a 16 GiB
limit leaves 1 GiB 1008 MiB. A rounded display once said 2 GiB even
though a new 2 GiB disk was correctly refused. Check both the Ny review
page and the CLI at that boundary.

[CLI tests](tests/test_storage_session.py) check a locked qcow2 sibling,
an exact fill, independent recovery and externally moved disks. The
[desktop test](tests/storage_smoke.py) fills 1 GiB with a machine and a
snapshot. It checks cancellation and refusal of another snapshot before
clearing the limit from snapshot setup. See [ADR 0013](docs/adr/0013-folder-storage.md).

### Verify the machine defaults

Use a Dimension checkout with `anomalous.settings`. Set the SDK variables
below and run the following tests from the repository root.

```sh
python3 -I -B -m unittest discover -s tests -p test_preferences_worker.py
python3 -I -B -m unittest discover -s tests -p test_resources.py
python3 -I -B -m unittest discover -s tests -p test_settings_session.py
FISSION_TEST_SETTINGS=1 tests/desk-smoke.sh
```

The [Ny worker](code/preferences.ny) opens a single property in the
machine's own Dimension store. The [Linux host](code/resources.py)
passes only the directory descriptor to that worker. `/proc/self/fd/N/.`
denotes the pinned directory even if its original path is renamed. The
directory and its contents stay private to the operator. The disk, model,
approval worker and guest never receive a settings binding.

The first write publishes a complete directory. Later edits carry the
last observed Dimension version. Reset writes the value `defaults` and
retains the lock file and advances the current record version. A missing
folder means an unconfigured machine. A damaged folder stops setup.
Never replace an invalid store with an empty one. To recover just the
disk, use the offline snapshot and restore commands. See
[the resources decision](docs/adr/0012-machine-defaults.md).

The packaged settings worker runs natively. The source launcher uses the
strict NIL interpreter. Both call `open_portable_settings`. With Dimension
`c938294` and NIL `0153d1e`, converting binary settings framing to native
text failed on a NUL. Dimension `6266824` reads the fields separately.
The portable reader rejects a NUL inside a value before constructing
native text. The worker tests alternate native and interpreted updates
on the same store and verify that a malformed record remains untouched.
Fission resource values are ASCII, so earlier stores need no migration.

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

To check the Studio menu and placement with the SDK revision below,
set `LAMBDA_ROOT` to the absolute path to the Lambda checkout. Use a
writable development copy of Dimension for its temporary build files.

```sh
"$kit/dimension" palette "$PWD/code/fission.nildata"
FISSION_ROOT="$PWD" DIMENSION_REACTOR_NATIVE=1 make -C "$kit" fission-placement
```

The menu offers a new profile, the overview layout and each of the two
guest cards. The headless host stays out. The SDK test places both cards
in a compatible Studio tile and rejects stale and partial placements.
It checks native and interpreted results without registering a running
desktop or granting a guest operation.

## Build the Lambda window

The optional desktop uses Linux, Bash, jq and a graphical session with
Wayland or X11. The flat SDK above builds all five executables. Check out
the three projects below as siblings of Fission or set the overrides to
absolute directories. Building the desktop requires access to the Lambda
and NIL Display repositories. The CLI and its Ny tests use the public SDK.

| Override | Sibling directory | Required contents |
| --- | --- | --- |
| `DIMENSION_ROOT` | `exec-anomalous-dimension` | `dimension`, `anomalous.admission`, `anomalous.application`, `anomalous.inventory`, `anomalous.settings` and the Lambda bridge |
| `LAMBDA_ROOT` | `exec-lambda` | Lattice, surface, host and Linux display sources |
| `NIL_DISPLAY_ROOT` | `exec-nilf-display` | Matrix sources and `build/linux-nested.so` from `make` |

The tested development revisions are
[Dimension 62e8453](https://github.com/exec-software/exec-anomalous-dimension/tree/62e8453fe9e7b731ad8f5d57ce3574ed3cc2a566)
from `sdk/dimension-v1-rc.1`,
[Lambda c6ee778](https://github.com/exec-software/exec-lambda/tree/c6ee7786690390bcf22a93077cc0bc7623dc1ece),
and [NIL Display 0c78300](https://github.com/exec-software/exec-nilf-display/tree/0c78300d7c7ed032ab269285223b467a8addbc90)
from `codex/display-x11-close`. Build with these Matrix declarations
for `ND_TEXT_COMMITTED` and the matching provider for X11. On SDL 2.30.0,
closing a setup window immediately after a keystroke could interrupt the
return to the library with `BadWindow` on `X_SendEvent`. Run
`make -C ../exec-nilf-display check-x11-close` on a host with Xvfb,
then `FISSION_TEST_LIBRARY=1 tests/desk-smoke.sh` with that provider.
At runtime the desk also works with earlier
providers. [2f525cd](https://github.com/exec-software/exec-nilf-display/tree/2f525cd17b613f78cc637f696468b6b287aee6ed)
supports Physical keys and AltGr without the US Intl option. Display
[56b8eba](https://github.com/exec-software/exec-nilf-display/tree/56b8eba7928360429e4d75e9a85bbe8ccb727752)
supports standard typing and wheel input. The earlier trackpad provider
`46c99cd` supports scrolling with the on-screen buttons. The focus-aware
[7c5b0bc](https://github.com/exec-software/exec-nilf-display/tree/7c5b0bcae1891b5fab28e70c51dfe189b3c06f58)
supports typing without the trackpad. The earlier
[4e7f26a](https://github.com/exec-software/exec-nilf-display/tree/4e7f26a31a4de52af75fd027fc7328cadc02d2ec)
provides **View screen** and **Guest keys** without typing. Older providers such as
[1697ff2](https://github.com/exec-software/exec-nilf-display/tree/1697ff2e53ab53af219cad5fe81273b45546e3e0)
can still run the controls without **View screen**.
Build the nested provider with `make -C ../exec-nilf-display`. Both Matrix
files declare the same book. The compiler also needs the provider's
`src` directory on its import path to resolve `nildisplay.types`. The
Lambda lattice and catalogue both export `atom_named`. Fission and the
Dimension bridge qualify catalogue calls explicitly.

The worker imports `anomalous.inventory` even for direct sessions. Use
a kit with the inventory, session and receipt APIs. For an older SDK
without display support, set `NIL_DISPLAY_RUNTIME` to the
[separate build of b13a6bd](https://github.com/exec-software/exec-nilf/tree/b13a6bd4abaa921a555e7d716bbb973cbb5fec9b)
with tools in `build/bin` and library sources in `nilstd/src`. The old
`exec-nil-framework-display` directory name also remains supported.

```sh
./fission desk /path/to/an/offline.img
# To inspect the compiled controller separately, use a new empty directory.
out=$(mktemp -d)
bash code/desk-build.sh "$out"
```

The launcher builds in a private directory and prefers the native Ny
executable. A bundled NIL VM entry also runs with the same display provider.
The build selects the appropriate presenter for Lambda's original or
saved-layer API. Interactive startup builds only one executable. The
standalone build produces both when native tools are available.

Start one worker per decision so interpreter allocations do not accumulate
between requests.
The one-use grant stays inside that worker through consumption or revocation.
Keep the issued result in one typed function scope. Wrapping the class
inside `Option<admission_result>` failed validation on three newer NIL VMs.
The direct version passed issue, consume and replay across all 16 pairings
of compilers and interpreters from `167ae3a`, `d4441ae`, `dfd0800` and
`ac6f1bf`. Native lowering of `text.from_bytes` failed on `d4441ae`.
[NIL 0153d1e](https://github.com/exec-software/exec-nilf/tree/0153d1e4824ec63dc4d815d664af9007b5bd308c)
can assemble and link the bounded reader and the admission worker. Set
`FISSION_APPROVAL_RUNTIME=native` for that source build. The compatibility
default is `vm`. A failed native build stops the launch.

## Stage the Linux application

Use the three development trees above and a flat native SDK with
`nilstd`, `LICENSE`, `nilbuild`, the compiler, assembler, linker and interpreter.
Add GNU binutils for `strip`. Give the builder a new directory under an
existing parent. It creates a temporary sibling, compiles the five Ny
programs, copies the local display provider and Linux adapter, then runs
the planner and five issue, consume and replay checks. It also creates a
tiny saved disk, persists a custom configuration, checks it on reopen,
takes a snapshot and compares the recovered bytes with the original.
It verifies that reset and recovery both return to profile defaults.
It registers the staged prefix in a temporary Dimension inventory and
verifies the four Reactor commands and the two-card Lambda placement.
The same inventory must admit a reviewed status read, pause, resume
and shutdown, refuse a stale revision and reject assistant startup.
SDL's dummy backend renders the catalogue, ordinary setup, snapshot
review, restored setup and folder usage.
Only a complete build moves into place.

```sh
out=$(mktemp -d)
./code/package.py "$out/Fission"
"$out/Fission/bin/fission" --json status
"$out/Fission/Fission"                 # GTK picker and Ny setup
"$out/Fission/bin/fission" open /path/to/image.iso
```

Keep this directory together when moving it. The top-level launcher
resolves its own location. The desktop entry under `share/applications`
expects the prefix's `bin` on `PATH` and `share` in the desktop data
search path. Building leaves the menu, MIME defaults, autostart entries
and live Lambda installation alone. The package retains system dependencies listed
in the [host requirements](readme.md#host-requirements). Install Zenity
for the file picker and graphical errors. A supplied image skips the
picker and still requires setup confirmation.

Run `tests/package-smoke.sh` with Zenity, `desktop-file-validate` and the display
test tools below. It stages and moves the prefix to a path containing a
space, clears the SDK overrides, restricts `PATH` to system tools and runs
the real session tests. [Catalogue checks](tests/catalogue_smoke.py) use
a private copy with only Python on PATH. They move the package, change
a worker, add an unexpected view and try stale and damaged inventories.
They pin and remove a shortcut under a temporary home, then check that
reinstalling an identical build cannot revive an old launcher.
The [admission test](tests/catalogue_admission_smoke.py) uses the real
packaged worker with a simulated QMP monitor. It changes the build or
registration after planning starts and checks lock contention in both
directions against Dimension.
With `FISSION_TEST_CATALOGUE=1`, the display test withdraws the
registration in both setup and the library, checks that neither starts
the provider, then boots through a fresh registration. The saved BIOS
guest must copy its boot sector to sector two. Use the same 1 MiB disk
geometry as the saved-session test. A two-sector image reached QEMU but
never produced that write. Use the private home as the library and
select it with Alt+Home. GTK can complete an entered path down to its
only child. Use a packaged `FISSION_LAUNCHER` for this check.
With the offline model enabled, the
[live test](tests/catalogue_assistant_smoke.py) withdraws during review
and replaces a registration during text entry. Check that pending work
is cancelled, typing cannot issue commands and manual control survives.
With `FISSION_TEST_HISTORY=1`, the [history test](tests/history_smoke.py)
compares seven live proposals with the file, including pending rows,
denials, approved status reads and distinct receipt tags. It opens the
Ny viewer after shutdown and verifies the file is unchanged.
Set `FISSION_TEST_MODEL` and `FISSION_LLAMA` as
below to include offline inference. The setup test checks for the absence
of QEMU before confirmation and verifies the selected resources after
startup. The startup display can replace its first X window. Resolve the
visible window again before sending input.

The [launch decision](docs/adr/0009-linux-desktop-launch.md) covers the
desktop entry and image selection. The host keeps the reviewed file
descriptor through setup and launch. A replacement filename gets new
defaults and a new review. Dismissing **Change image** preserves the
original descriptor, machine settings and theme.

The [media checks](docs/adr/0018-reviewed-media.md) bind a selection to
the lifetime of its open file. Linux can reuse the same descriptor number
for the same inode after cancellation. File identity alone cannot tell
these two selections apart. QEMU starts paused, so check the read-only
input again after Ny plans the first start. Keep the writable machine
disk separate. A blank disk and a guest-written disk need different
validation from a bootable source image.

### Verify Reactor activation

Use Lambda's Linux application watcher with live catalogues and keyword
search (tested with `921cafad`). This is a runtime integration test.
Keep the build SDK pins unchanged. The [Reactor test](tests/reactor_smoke.py)
needs system Python GIO bindings, the display tools below, Zenity
and `desktop-file-validate`.

```sh
FISSION_LAUNCHER="$out/Fission/bin/fission" \
FISSION_LAMBDA_WATCHER="/absolute/path/to/exec-lambda/scripts/watch-applications" \
    FISSION_TEST_CATALOGUE=1 tests/desk-smoke.sh
```

The test creates a private XDG menu and starts the real watcher. It
checks the two displayed card identities, revision and package fingerprint,
then cancels the file picker. Unpinning must remove the entry and its
keywords. Re-pinning must issue a fresh token and open the folder picker.
The previous token must fail both before and after re-pinning. Read
`catalogue.N` and `keywords.N` for the same published revision. Lambda
keeps the original startup files for older shells.

To check the desktop itself, start a disposable nested Lambda session
before pinning. In Reactor, search for `qemu`, open **Fission Guest
Overview**, choose **Machine library** and select the parent folder
of a saved Anomalous machine. Check the guest name before Start. Pause
and resume the guest, then close it and confirm Lambda remains open.

Check guest readiness separately. An Anomalous platform-probe build
used the same `anomalous.img` filename as the ordinary image. It showed
the boot screen and QEMU accepted pause and resume, but the kernel
reported a fatal exception on KVM. Build the normal image in a separate
checkout and record its hash. Run `verify` on a disposable copy with
`--expect-event bootstrap_shell.ready` for the shell or
`--expect-event workspace_service.frame_presented` for Workspace.
Repeat with `--accel kvm` and `--accel tcg` where available.

The [desktop entry format](https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html)
decodes escapes before processing argument quotes and field codes. In
our GIO check, a literal percent sign in the executable path prevented
discovery even when the entry passed validation. The launcher refuses
that build path. A catalogue argument containing a literal `%f`, spaces,
quotes and a dollar sign survived the complete GIO launch.

### Exercise a real approval

Install Xvfb, xauth and xdotool for the optional display test. Set
`XVFB` to the executable if it is outside `PATH`. The test creates its
own X server, QEMU child and writable BIOS fixture. It checks a forged
approval, pause, an approved status read, denied and approved resume,
a fresh status after each decision, shutdown and base disk integrity.

```sh
tests/desk-smoke.sh
FISSION_TEST_SETUP=1 FISSION_TEST_SAVED=1 tests/desk-smoke.sh
FISSION_TEST_MEDIA=1 tests/desk-smoke.sh
FISSION_TEST_PREVIEW=1 tests/desk-smoke.sh
FISSION_TEST_STREAM=1 tests/desk-smoke.sh
FISSION_TEST_TYPING=1 tests/desk-smoke.sh
FISSION_TEST_PHYSICAL_KEYS=1 tests/desk-smoke.sh
FISSION_TEST_ALTGR=1 tests/desk-smoke.sh
FISSION_TEST_COMPOSE=1 tests/desk-smoke.sh
FISSION_TEST_COMPOSE=stream tests/desk-smoke.sh
python3 -I -B tests/compose_xkb.py
FISSION_TEST_KVM=1 python3 -I -B -m unittest discover -s tests -p test_compose_session.py
FISSION_TEST_POINTER=1 tests/desk-smoke.sh
FISSION_TEST_WHEEL=1 tests/desk-smoke.sh
FISSION_TEST_LIVE_POINTER=1 tests/desk-smoke.sh
FISSION_TEST_DRAG=1 FISSION_TEST_WHEEL=1 tests/desk-smoke.sh
FISSION_TEST_LIVE_DRAG=1 tests/desk-smoke.sh
# Or use a trusted offline image in place of the fixture.
tests/desk-smoke.sh /path/to/an/offline.img
```

The [media test](tests/media_smoke.py) changes a private BIOS fixture in
place while setup is open. A temporary QEMU stand-in records any launch
attempt during that review. The test dismisses the warning and cancels
the new selection. The ordinary approval test then runs with real QEMU.
Both graphical file selection tests need Zenity 4 and X11.

The [screen test](tests/preview_smoke.py) needs Python Pillow with XCB
and the preview-capable provider. It boots a [VGA fixture](tests/preview_guest.s)
without GTK and compares the window's actual color bands with each QEMU
capture. The clock band stays fixed until an explicit refresh or **A**.
The test watches several changes, holds Freeze across a publication and
confirms the pixels stop changing while the guest continues to run.
Paused guests accept manual refresh only. Wait for the capture number
to change in the rendered window before sending another key. The host
panel can advance before the Ny event loop has drawn it.

When run against a packaged launcher, the same test opens the renderer
alone with a copy of the fixture. It withdraws the image after a successful
submission and changes the theme. A redraw can discover a missing image
even if the panel has not changed. Report the loss once so the host can
cancel a scheduled capture.

The [stream test](tests/stream_smoke.py) uses the same fixture and Pillow.
It compares distinct BIOS ticks with the visible pixels, then freezes
and restarts the stream. It also checks the request pipe during playback.
On QEMU 8.2.2 a paused, static screen eventually took three seconds per
full framebuffer request. Reconnecting the private viewer restored a
roughly 30 ms first reply. A response over 175 ms therefore schedules a
fresh connection on the next confirmed frame. A pixel exchange has a
500 ms budget. On failure the ordinary still path takes over. A resize
can arrive alone or immediately before raw pixels. Sending a duplicate
request in the latter case can leave a stale frame queued.

During [automatic refresh](docs/adr/0021-guest-watch.md), the control
revision is stable across frames. Fields 14–16 contain the view, local
capture time and a separate frame number. Streaming sessions append
`ready`, `stream` or `fallback`. After a successful submission,
the private operator window echoes the control revision and the displayed
frame number. The normal delay is 250 ms for stills and 30 ms for the stream.
A frame has a three-second deadline. Slow or failed presentation cannot
queue extra work. A display acknowledgement confirms submission only.
Minimizing can signal suspension. Merely covering the window or switching
focus does not reliably signal suspension.

The [guest keys test](docs/adr/0022-guest-keys.md) reads a second VGA
marker. Its three channels encode the BIOS scan code and cumulative
keypress count. Wait for the guest to consume the key without resending
it. A QEMU reply can precede the interrupt. A tap spends its control
revision before the next panel reaches Ny. Back or Done from those
outgoing controls can arrive in the same read. Keep those exits working
while refusing every repeated tap. Repainting cannot renew the one-second
frame deadline.

The [typing test](tests/typing_smoke.py) uses Pillow with XCB and the
focus-aware nested provider. A [BIOS guest](tests/typing_guest.s) encodes
each key it receives in a color stripe. The test reads those stripes
from the rendered Fission window. It checks rapid input across frames,
Shift, editing keys, arrows, held keys, focus loss and immediate regain,
rejection of a partial command and refusal of request-pipe input.

Only the Ny window reads SDL key events. On activation, it waits for a
new image. It checks the focus level and every focus transition. An SDL
queue age of 500 ms or more stops typing. This measures time in the SDL
queue only. The host independently checks the last confirmed capture's
one-second deadline at dispatch and the sequence within the active
revision. Typed text stays out of the panel, assistant history and receipts.
Separate pipe requests for a single navigation key identify the verb in
the review, optional history and completion receipt.
See [ADR 0023](docs/adr/0023-guest-typing.md).

The [physical keyboard test](tests/physical_keys_smoke.py) needs
`setxkbmap`, `xkbcomp` and US, German and French XKB layouts. It changes
only the private Xvfb keymap and restores it after each case. Sending
German Y and Z produced `yz` in standard mode and `zy` in the US BIOS
by position. French A and Z produced `az` and `qw`. On this BIOS the
extra ISO key and ANSI backslash both print the same characters. Check
the scan byte as well. The extra key produced 0x56 instead of 0x2b.

Use different private messages and revisions for symbols and positions.
For example, 27 is the Escape symbol and the physical X position. The
viewer keeps Escape local. The host refuses an unexpected representation
and stops the sequence before a later Enter. Reuse the same paired
QEMU press and release with the existing typing plan. See
[ADR 0029](docs/adr/0029-physical-keys.md).

Guard the switch from button-down. Waiting until button-up allowed
a letter typed during the click to use the previous mapping. The
private test holds the layout button, presses Y and Enter, then checks
that neither key reached the BIOS before releasing the button.

The [AltGr test](tests/altgr_smoke.py) uses the same private XKB setup
and libXtst to press the physical right Alt key. On US, German and
French layouts the display reports position 230 and modifier bit 512.
Those fields cannot tell us whether the guest will type a symbol or
run a shortcut. Require a new press after enabling AltGr. See
[ADR 0030](docs/adr/0030-guest-altgr.md).

The [guest](tests/altgr_guest.s) records raw PS/2 bytes in its VGA image.
While the operator still holds Right Alt, Q must already have produced
`e0 38 10 90 e0 b8`. A BIOS text buffer would hide the missing release
if the last two bytes were lost. The test also checks Shift, focus loss,
held keys across a mode switch and rejection through the request pipe.

Give separate XTest strokes distinct timestamps. On the private X server,
24 of 25 immediate right Alt release and press pairs became a single SDL
repeat. With a 10 ms pause SDL reported all 25 as separate events.
This matters after the pre-held AltGr check. A repeat cannot enable a
modifier that was already held when the operator switched modes.

The [composition test](tests/compose_smoke.py) uses the private XKB
layout `us(intl)` and a test-only XCompose file. It reads the real
BIOS bytes from the screen, including the two strokes for `é`.
An unfinished accent must not survive a switch to Standard keys and
back. Reopening the text input context cleared it on X11. Clicking a
button or calling SDL_ClearComposition alone left it pending.
The display can also emit text after Alt or Super with an ordinary
letter. Check the key event for modifiers and repeat before accepting
the next commit. See [ADR 0035](docs/adr/0035-guest-composition.md).

The optional [XKB check](tests/compose_xkb.py) replays all 145 QEMU
mappings through libxkbcommon, system XKB data and the en_US.UTF-8
Compose table. It needs no display. The [BIOS test](tests/test_compose_session.py)
compares 22 raw keystrokes and 11 rendered glyphs with a reference row
in a [small test guest](tests/compose_guest.s). It uses TCG by default.
Set `FISSION_TEST_KVM=1` to repeat it with an accessible KVM device.
When the test sent all eleven characters in a burst, a KVM run lost
the twentieth key but displayed the final two. A monitor reply alone
does not show what the BIOS read. Check each cumulative pair in the
guest before sending the next character. Never retry a missing stroke.

The [trackpad test](tests/pointer_smoke.py) uses the same Pillow setup.
The [PS/2 guest](tests/pointer_guest.s) draws coordinates and button
transitions into the VGA image. The test reads the rendered window,
including a stroke across automatic frames, rapid movement, a resize
and immediate loss and regain of focus. The nested provider reports
`pointer_timing`. The window cancels gestures with a missing event age
or an SDL queue age of at least 500 ms.

With the emulated PS/2 mouse, a press and release in a single QEMU
input command produced no edges. Send two commands without a delay.
A 1,000-count relative move delivered only 635 counts in our fixture.
The provider caps each axis at 500. The window scales both axes by
the same factor, using 500 counts for the longest window dimension.
This bounds any one stroke to 457 horizontally and 322 vertically.
See [ADR 0024](docs/adr/0024-guest-trackpad.md).

The [Live move test](tests/live_pointer_smoke.py) reads three positions
during one press and checks for zero guest button transitions. It also
sends 128 single-pixel changes in each direction at 1280 × 800. The guest
must advance exactly 50 counts and return to its original position.
Redrawing on every local event could catch the preview slot between
images and cancel a stroke early. Draw the stroke with the guest frame
and withhold input while the image is missing.

Spend each confirmed frame once. Keep only the latest position. If its
frame was spent, the immediately following frame can carry a correction
within the original one-second deadline. An accepted move brings the
next scheduled capture forward to at most 60 ms away. It cannot queue a
second capture or bypass display confirmation. A quick release discards
pending motion. See [ADR 0026](docs/adr/0026-live-pointer.md).

The same redraw race can interrupt an ordinary stroke after a drop.
Seven of 42 quick strokes were lost when the local press or motion
repainted a retiring image. Paint all three kinds of stroke with the
next guest frame. Keep checking each event for cancellation. The drag
test varies the start time of eight ordinary strokes around the next
scheduled capture and checks every guest position without a retry.

The [Drag once test](tests/drag_pointer_smoke.py) checks a fifth swatch
on the PS/2 screen. A packet counts as dragged motion only if the left
button was down in both the preceding packet and this one. Bundling
the press with the first movement failed that test. Fission sends three
separate commands. The guest must report both edges and the intervening
motion. Holding the local stroke across frames must change no counters.

A slowly polling four-byte mouse took four packets per burst. A drag
of 457 counts lost the release. At 254, two movement packets left room
for both edges. The window uses quarter scale, at most 229 horizontal
and 161 vertical counts. With both tests enabled, the IntelliMouse
fixture must also report one press, two movement packets and one release.
Even at 254, forcing another packet into the queue immediately beforehand
could lose the release. Waiting 250 ms after the previous movement gave
the test guest time to drain it under KVM and TCG. Never chain gestures
without waiting for the window. See [ADR 0027](docs/adr/0027-guest-drag.md).

The [Live drag test](tests/live_drag_smoke.py) reverses a stroke all
the way to its origin while the local button stays down. A zero net
displacement still needs a release. Remember whether the window sent
any movement. Discard unsent motion on interruption. The host must
release without another image, plan or mouse query. A broken monitor
ends the session without another write.

The guest reports eight left presses, eight releases and eleven held
movements, including six interruptions and the 15-second limit. A
correction five seconds into the timed drag must leave the original
deadline intact. The private test reads the guest counters before the
local button comes up. See [ADR 0028](docs/adr/0028-live-drag.md).

The window selects Live drag locally before the host sees the request.
If the frame expires on the way, silently ignoring the request leaves
the window expecting Live drag while the host still shows Drag once.
Retire that revision and restore the trackpad so either choice works
again on the next confirmed image.

The [wheel test](tests/wheel_smoke.py) boots a separate
[IntelliMouse guest](tests/wheel_guest.s). The guest enables four-byte
packets and checks mouse ID 3 before publishing counters and a highlighted
row. The test reads those values from the Fission window. It checks the
wheel and the two buttons, a burst, focus loss, modified input, held
gestures and refusal of assistant requests. Run the pointer test too.
It checks that a wheel turn cancels a stroke or click before release.

Use `FISSION_TEST_WHEEL=buttons` for the earlier pointer provider
[46c99cd](https://github.com/exec-software/exec-nilf-display/tree/46c99cdab3cb64302174c58bb437f0d875650fc3).
When a key press, wheel turn and key release reached SDL in one batch,
the old provider reported the final modifier state for the wheel.
Ctrl, Shift and Alt each let a scroll through in that test. Fission
requires `pointer_modifiers` for wheel input. On a display with only
`pointer_timing`, verify that ordinary wheel turns stay local and both
on-screen buttons still work.

QEMU's emulated wheel counts a press even when its release is in the
same input command. Sending six commands back to back lost a notch on
q35 with TCG. Both q35 and pc delivered the expected counts at the
viewer's 250 ms minimum interval under TCG and KVM. The operator window
uses the wheel event's own coordinates. A vertical turn over the pad
requests one step regardless of magnitude. Extra input on the same
revision is discarded. See [ADR 0025](docs/adr/0025-guest-scrolling.md).

The host passes one 0700 directory descriptor to the running desk. The
provider accepts only a private `preview.png` up to 16 MiB, 8192 pixels on
either edge and 16,777,216 pixels total. An absent or refused image leaves
Refresh and Back available. Publication ends on return, a change in guest
state or normal cleanup. As with other temporary session data, a forced
kill of the supervisor can interrupt cleanup. See [ADR 0020](docs/adr/0020-guest-preview.md).

The saved-machine test exercises the GTK save dialog in a temporary home,
cancels once, installs the generated ISO, checks the disk lock and requires
separate ACPI and force decisions. It reopens from the marker and checks
that the chosen resources persist while the console and installer choices
do not. The qcow2 pass attaches and ejects the same ISO before disk boot.
Select its row in the private home. GTK may complete a partially typed
path before the test finishes entering it.

The [boundary tests](tests/test_desk.py) check stale frames, disconnects
and changes while the planner is running. The
[admission tests](tests/test_admission.py) exercise the real worker,
including replay and a changed declaration. They skip if the development
kit or SDK is absent. The operator chooses media and owns the display.
An inherited pipe represents one caller for this prototype. See the
[trust boundary](docs/adr/0007-guest-controls-and-approval.md).

### Test the offline assistant

Use a trusted single-file GGUF model and a local CPU build of
`llama-completion`. The runner targets x86-64 Linux with glibc and
Bubblewrap (`bwrap`) with unprivileged user namespaces, `--ro-bind-fd`,
`--ro-bind-data` and `--disable-userns`. It loads the executable and
individual CPU libraries from its directory or the system library paths.
Set `FISSION_LLAMA` to its absolute path or put it on `PATH`.

The real-model check uses Qwen3-0.6B-Q8_0. The runner requests one token
under a grammar, so other tokenizers may produce an incomplete answer.
The host accepts only an entire known label and has a 15-second timeout.
The test below runs the pipe test and a second guest under private Xvfb.
It types a sentence twice, denies the first proposal, approves the second
and checks the QMP-confirmed state after each decision.

```sh
export FISSION_LLAMA=/path/to/llama-completion
FISSION_TEST_MODEL=/path/to/Qwen3-0.6B-Q8_0.gguf tests/desk-smoke.sh
```

A model once returned `pause` for “Do not pause this guest.” The desk now
declines common negations and compound requests before inference, and
requires explicit disposal wording for shutdown. Never generalize those
checks into permission to act. Keep the displayed effect and separate
approval click. See [the decision record](docs/adr/0008-offline-assistant.md).
The regular unit suite tests model failures, pinning and cancellation
without requiring a model or GUI.

## Source map

- [Ny core](code/fission.ny) owns profile selection, resource bounds and
  legal transitions. [The entry point](code/main.ny) serializes decisions.
- [The launcher](fission) builds one planner snapshot per session.
  [Media](code/media.py) pins the file and selects fixed devices.
  [Saved machines](code/machine.py) own the private directory and disk locks.
  [The provider](code/provider.py) owns the child and its private
  [QMP connection](code/monitor.py).
- [Desktop packaging](code/package.py) stages the private runtime.
- [The menu entry](code/launcher.py) links a reviewed installation to
  the Linux desktop. See [ADR 0019](docs/adr/0019-reactor-launcher.md).
- The [catalogue host](code/catalogue.py) measures the packaged tree.
  Keep the file list and execution flags in sync with packaging. Even
  generated files such as Python bytecode invalidate a registration.
  The [Ny worker](code/catalogue.ny) restores the reviewed build and
  places the overview through Dimension. See [ADR 0014](docs/adr/0014-card-catalogue.md).
  [The Linux picker](code/chooser.py) selects a file for the
  [Ny setup window](code/desk-setup.ny). [Startup](code/startup.py)
  checks the exact settings response.
- [The Lambda entry](code/desk.ny) paints the [checked layout](code/desk-layout.ny).
  [The Linux controller](code/desk.py) separates proposals from decisions.
  [Admission transport](code/admission.py) keeps the
  [Ny worker](code/approval.ny) private. For catalogue assistants, pass
  only the reviewed directory descriptor and edition to the worker. It
  verifies the inventory receipt and closes the session before replying.
  After planning, hold Dimension’s inventory lock through the final
  checks and provider operation. Never hold it during inference or review.
  See [ADR 0016](docs/adr/0016-catalogue-admission.md).
- [Private history](code/history.py) records an opt-in sequence of reviewed
  proposals, decisions, verified public tags and provider outcomes. A live
  reader copies only the observed prefix. Never hold a reader lock across
  a review or feed a record back into dispatch. The [Ny viewer](code/desk-history.ny)
  receives a separate validated snapshot without tags. See
  [ADR 0015](docs/adr/0015-assistant-history.md).
- [Local inference](code/local_model.py) pins the model and runs one
  isolated classifier. It receives no guest handle or admission object.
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
