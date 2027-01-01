# Fission

Fission runs x86-64 virtual machines for
[Anomalous](https://github.com/exec-software/exec-anomalous) development.
**Ordinary boots are disposable.** Choose **Save machine** to keep disk
changes in an independent copy or install an OS from a BIOS or UEFI ISO.
Before making a change you may want to undo, take an
[offline disk snapshot](#take-and-restore-a-snapshot). Use
[Folder usage](#manage-folder-storage) to see how much virtual disk
capacity the machines and snapshots share. Choose [Archive](#back-up-a-disk-to-a-usb-drive)
to take a compressed disk copy to another drive.

This pre-alpha runs on Linux. Ny chooses the machine profile and checks
each state transition. A Python host adapter drives QEMU with KVM or
software emulation. The optional Ny desktop uses the
[Dimension application](code/fission.nildata) to lay out Lambda controls
and check one-use approvals for a single guest. A packaged build can also
[open both cards through a personal catalogue](#use-a-personal-catalogue)
and [launch that overview from Lambda Reactor](#launch-from-lambda-reactor).

[Open the development hub](#open-the-development-hub) for images on
multiple drives. [Browse a machine library](#browse-a-machine-library) to see saved
machines, snapshots, portable archives and bootable ISOs together.

[Support Execute Software on Ko-fi](https://ko-fi.com/execsoftware)

## Open the development hub

Run `Fission --hub` from the unpacked application or `./fission hub --window`
from a development checkout. **Add image** remembers a local file or a
saved machine's `machine.fission` marker. Choose a platform and a short
name. The label tells Fission which setup to suggest. It cannot identify
the installed OS, drivers or CPU architecture.

| Platform | What opens on Linux |
| --- | --- |
| Linux | PC setup with 2 GiB and two CPUs. Use [Options](#integrate-a-linux-desktop) for VirGL and text sharing. |
| Anomalous | The existing Ny profile and guest status display. |
| Windows | PC setup with 4 GiB and two CPUs. An ISO offers UEFI when available and a 128 GiB disk if you choose **Save machine**. |
| Android | Open an installed SDK device or [install and open an APK](#install-and-open-an-android-app). An Android PC ISO uses PC setup. |
| macOS | A local reference marked **Mac required**. Running it needs a future [Mac virtualization provider](https://developer.apple.com/documentation/virtualization/running-macos-in-a-virtual-machine-on-apple-silicon). |
| iOS | A local reference marked **Mac required**. [Xcode Simulator and device testing](https://developer.apple.com/documentation/xcode/running-your-app-on-simulated-or-physical-devices) are separate from booting a PC image. |

Press **1–6** or click a row to review it. **Esc** returns from setup.
Saved resource settings take priority. Starting a saved machine can
change its disk. **Forget** removes only its reference. **Refresh** checks
the files again after a drive is reconnected. Re-add a replaced image.
Use **Library** to review snapshots, archives or a folder of machines.

**Windows 11 support stops at an installer boot test.** Setup reached its
language picker on a disposable SATA disk. Fission has no virtual TPM
and Secure Boot is disabled. Review [Microsoft's VM requirements](https://learn.microsoft.com/en-us/windows/whats-new/windows-11-requirements#virtual-machine-support)
before planning an installation. Imported disks may need different
storage drivers and firmware. Keep existing VMs powered off and backed up.

```sh
./fission hub add linux /path/to/linux.iso --name "Linux lab"
./fission hub add anomalous /path/to/Workspace.fission --name Workspace
./fission --json hub
./fission hub open Workspace
./fission hub forget "Linux lab"
```

The private directory defaults to `$XDG_STATE_HOME/fission/hub` or
`~/.local/state/fission/hub`. Use `hub --store DIR` before the operation
for a separate index. Keep it outside machine folders. Its file contains
absolute paths for up to 128 references. The display and inventory omit
paths. The first 128 matching SDK images appear automatically.

### Run a disposable Android device

Install the [Android Emulator](https://developer.android.com/studio/run/emulator-commandline),
Platform Tools and an x86_64 system image in a trusted SDK. Set
`ANDROID_HOME` or use `~/Android/Sdk`. The launcher requires KVM, Linux
user and network namespaces, a merged `/usr`, system Python and bubblewrap
with `--ro-bind-fd`. For a window, also install Xephyr and use X11 or
XWayland. Choose an exact ID from the list.

```sh
./fission android list
./fission android verify android-36/google_apis/x86_64 --disposable
./fission android run android-36/google_apis/x86_64 --disposable
```

Verification waits up to five minutes for Android to report boot
completion, then stops the guest. Each session starts an offline device
with 2 GiB RAM, four virtual CPUs and software graphics. It has no host
clipboard, host ADB connection or agent access. Closing the window
discards its data. Existing Android Virtual Devices stay separate.

### Install and open an Android app

Choose **Android** in the development hub. On an SDK row, click
**Install APK** or press **Shift** plus the row number. Pick a single,
signed APK. Check the device, filename, byte count and SHA-256 against
your build, then choose **Install and open**. **Back** cancels without
starting a device. For an empty device, choose **Emulator** instead.

The file is copied into sealed memory **before** confirmation. If your
build system replaces the original while the dialog is open, the device
still receives the reviewed copy. The host accepts regular files up to
512 MiB without symlinks. The digest identifies a build. Only choose
apps and SDK images you trust.

For a repeatable smoke test, use the exact ID from `android list`.
The optional `--apk-sha256` rejects a mismatched build before boot.

```sh
image=android-36/google_apis/x86_64
apk=/path/to/application.apk
digest=$(sha256sum "$apk" | cut -d' ' -f1)
./fission --json android verify "$image" --disposable --apk "$apk" --apk-sha256 "$digest"
./fission android run "$image" --disposable --apk "$apk" --apk-sha256 "$digest"
```

Fission runs [ADB](https://developer.android.com/tools/adb) inside the
fresh device's private network. It checks that exactly one package was
added and that the installed base APK has the same digest. Android
must report a successful launcher activity start for that package.
`verify` reports `app_started`, the package ID, size and digest, then
discards the device. A successful start alone cannot tell you whether the
app keeps running. Use `run` to interact with it until you close the
window. Closing the outer display before launch confirmation reports
`cancelled` and exits with status 130. After confirmation, `closed`
includes the package ID. An image's first-run screens may also appear.

This path requires bubblewrap with `--ro-bind-data`, a compatible APK
with a launcher activity and a device with the required CPU architecture.
Split APKs, app bundles and updates to preinstalled apps are unsupported.
Android still handles runtime permissions. No host ADB, personal phone,
existing emulator or connected assistant is used. Try the
[touch test](tests/android-demo/readme.md) with the installed SDK.

## Open a virtual machine

On an x86-64 Linux desktop, launch **Fission** from an unpacked
[desktop build](seed.md#stage-the-linux-application) or run
`./fission open` in a configured development checkout.

1. Pick a trusted, offline disk or bootable ISO. You can also pass the file directly
   with `fission open IMAGE`. Fission checks the file and shows the settings
   before starting QEMU.
2. Adjust memory, processors, hardware acceleration and **Guest display**.
   Click the display setting or press **V** to cycle through **Separate
   window**, **Desk preview** and [**Local stream**](#stream-in-the-desk).
   Choose [**Options**](#integrate-a-linux-desktop) beside **Separate window**
   for mouse, 3D graphics and clipboard settings.
   **Change image** opens the picker again. Dismissing it keeps your
   previous selection and settings. **Esc** in setup exits without a VM.
3. Choose **Start guest**. The controls open in a Lambda window. The
   separate guest console is on by default. Press **P** in the controls
   to pause or resume, then **Q** and **Discard** to finish.

Setup keys are **M/N** for more or less memory, **C/X** to add or remove
a CPU, **A** for KVM or TCG when hardware acceleration is available, **V**
for the console, **F** for firmware, **T** for the theme, **O** to change the image and **S**
to start. The file chooser's Enter key cannot start a guest. The theme
carries over to the controls for that session.

### Integrate a Linux desktop

Leave **Separate window** selected and choose **Options** (**G**).
Choose **Done** to return to setup and check the summary before starting.
These settings apply to one launch. Switching away from the separate
window resets them. Attaching or ejecting an installer turns sharing off.

| Option | Behavior |
| --- | --- |
| Mouse **M** | **Tablet** is the default. After the guest activates the USB tablet, move in and out without clicking to capture or using a release shortcut. Hover leaves keyboard focus alone. Choose **Relative** for a legacy guest or the desk's Trackpad. |
| 3D graphics **G** | Opt in to [VirGL](https://www.qemu.org/docs/master/system/devices/virtio/virtio-gpu.html) with QEMU GTK OpenGL and a virtio GPU. Use a trusted image with a compatible kernel and Mesa. KVM accelerates the CPU separately. |
| Clipboard **C** | Share new plain text copies in both directions. The host needs X11 or XWayland, Python GObject bindings and GTK 3. Start the guest's spice-vdagent service and graphical session agent. Use the normal copy and paste shortcuts in each application. |

**Share only with a trusted guest.** While sharing is on, copied passwords
can cross the boundary and the guest can change what you paste next.
The bridge handles UTF-8 text up to 256 KiB. It ignores files, images
and the middle-click selection. It does not import the existing host
clipboard at launch. An oversized guest message can stop sharing for
that boot. Clipboard managers may retain copies after the session ends.

```sh
./fission desk linux.qcow2 --window --gpu --clipboard
./fission run live.iso --window --relative
```

All three switches require `--window`. Omit `--gpu` if your QEMU build
or host display cannot initialize OpenGL. A successful boot alone does
not prove hardware rendering. In the guest, check the renderer with
`glxinfo -B`. Look for VirGL backed by your GPU. LLVMpipe indicates
software rendering. Some accelerated displays cannot provide a still
through QEMU. If the desk preview is unavailable, use the separate
window. A declined `screen` command in `run` leaves the session running.

### Choose BIOS or UEFI

Setup selects UEFI for an EFI-only installer. A new machine starts
with BIOS selected when both modes are available, except for a Windows
installer opened from the hub. Click the firmware
button or press **F** to switch. An attached installer's boot entries
determine the available choices. Secure Boot is off.

**Saved machines keep UEFI boot entries.** Start a saved machine in
UEFI mode once and Fission will select UEFI again when available.
Choosing BIOS for one boot leaves the saved settings intact. Saving
or resetting memory and CPU defaults has no effect on firmware.
Temporary sessions get fresh UEFI settings on every launch.

Keep the private `uefi-vars.fd` file with the powered-off machine when
moving its folder. **Snapshots and portable archives include saved
UEFI settings**, even after a one-time BIOS override. On restore, setup
selects UEFI again. Older disk-only backups remain readable. With those
copies you may need to select UEFI and choose a loader manually.

Backup and recovery work without OVMF installed. To boot the recovered
guest under UEFI, use a compatible host firmware pair. Fission refuses
unsafe permissions or a store whose size differs from the host template.
Matching sizes alone cannot guarantee compatibility across releases.

The CLI accepts `--firmware auto`, `--firmware bios` or `--firmware uefi`
with `inspect`, `desk`, `run` and `verify`. An incompatible request stops
before launch. Use `inspect` to see the offered modes and planned choice.
The `uefi_variables` field reports `create`, `existing`, `temporary` or
`unused`. Inspection never creates a store.

```sh
./fission --json inspect /path/to/install.iso
./fission inspect Test.fission --cdrom /path/to/install.iso --firmware uefi
./fission desk Test.fission --cdrom /path/to/install.iso --firmware uefi --window
./fission desk Test.fission --window
```

## Browse a machine library

Use **Open Machine Library** in the Linux desktop launcher's actions
menu, or pass a folder to the unpacked `Fission` launcher. You can also
choose a folder with `./fission library --window`.

```sh
./fission library ./Machines --window
./fission library ./Machines
./fission --json library ./Machines
```

The window shows one folder's contents, disk capacities and free space.
Click a row or press **1–6** to review it. Machines open in setup.
Snapshots and archives open in recovery. **Esc** in setup returns to the
library. Starting a guest always requires a separate decision.

Press **F** or **/** and type part of a displayed name. For example,
typing `linux` finds both `Alpine Linux` and `Linux Mint`. Results update as
you type. Press **Enter** to keep the results and use shortcuts again.
Click a type tab to narrow the search. **Esc** or the **×** clears it.
The search survives refresh and a return from setup, and ends when you
close the library. It accepts up to 32 printable ASCII characters except
`|`. Spaces count and letter case doesn't matter.

For a folder of installers, press **I** or click **ISOs**. The **Format**
column shows **BIOS**, **UEFI** or **BIOS + UEFI** from each disc's boot
catalogue. Select a disc to review the firmware and resources. Start a
temporary session to try the disc, or choose **Save machine** to install
onto a new disk. Fission opens the ISO read-only.

To boot an **existing saved machine** from a recovery disc, select the
machine first. In setup, press **I** for **Attach ISO**. Search this
folder's discs with **F**, then press **Enter** and choose a result.
Use **Other ISO** (**O**) to browse elsewhere. **Back** keeps your
machine settings and leaves the disc drive empty. Your original library
search stays separate.

Check the attached disc and firmware in setup. **I** ejects it and
**S** starts the guest. An installer can overwrite the saved disk, so
take a snapshot first. The disc detaches when the session ends.

| Key | Action |
| --- | --- |
| **M**, **B**, **E**, **I**, **0** | Show machines, snapshots, archives, ISOs or all items. |
| **N**, **P** | Next or previous page. |
| **R** | Refresh the folder after adding files or closing a machine. |
| **O** | Open an image. **Save machine** suggests a name in the library. |
| **T**, **Esc** | Toggle the theme or close the library when the search is clear. |

**In use** means the file or machine was locked during the scan.
**Unavailable** means Fission could not safely open it. Check ownership,
permissions and the disk format. If the folder moves, reopen it. If a
disk changes, refresh and review the new entry. Listing reads metadata.
Use **Check disk** to verify a backup before relying on it.

Fission lists up to 256 items directly inside the selected folder.
It ignores unrelated files and does not search subfolders. The text
and JSON commands need only Python and the launcher. JSON retains the
full filenames. The desktop shortens long names and replaces unsupported
characters. When two labels look alike, the library numbers them and
asks you to confirm the full, escaped filename before setup. A damaged
preferences file leaves the other entries available. Check the name and
disk details in setup before starting.

The library recognizes `.iso` in any letter case. A damaged disc or one
without a supported boot entry appears as **Unavailable**. Use **Open
image** for other filenames. The size shown for an ISO is its file size.
ISOs use physical space but do not count against the virtual disk limit.
In JSON, ISO rows have `category` set to `iso`, `capacity` in bytes and a
`boot_modes` list. Unavailable discs have an empty list and zero capacity.

## Keep a machine

Choose **Save machine** or press **K** in setup. A raw or qcow2 image
gets a separate writable copy. For an ISO, choose a blank disk size with
the **−** and **+** buttons or **[** and **]**. The default is 8 GiB.
Use **Disk format** or **Q** to switch between raw and qcow2. Raw is
the default. Choose qcow2 if the installer and the installed guest
support a VirtIO block disk. For a new qcow2 disk, the Linux host needs
`qemu-img`. Run `./fission status` to check the `qemu_img` field.

Select **Save and start** and choose a new name. Fission appends
`.fission` and creates a private folder. It never replaces an existing
machine. Cancelling the save dialog takes you back to setup with the
chosen format and capacity. Returning to **Use temporary** clears the
format choice.

To reopen, choose **machine.fission** inside that folder. You can also
pass the whole folder on the command line. Reopening uses any resource
defaults you saved. Every session starts with fresh permissions. RAM
contents and assistant conversations are never saved. Keep the folder
intact. Use **Attach ISO** or **I** on a saved raw or qcow2 machine
to boot an installer or recovery disc. To detach it before starting,
choose **Eject ISO** or press **I** again. The disc is read-only and
detaches when the session ends. **An installer can overwrite the saved
disk.** Take a snapshot first and select the firmware your guest uses.

When the installer reboots or shuts down on its own, the ordinary
desktop returns to setup. Look for **ISO detached** and the name of the
saved machine. Check the firmware and resources, then press **S** to
boot from disk. Press **I** if the next installation stage needs the
disc again. **Esc** leaves the machine off. The guest may have exited
before installation finished, so check the installer's own result.

The disk stays locked until you leave setup. This return to setup is
available from **Open** and the machine library. A power command from
Fission, an outstanding approval, or an error ends the session instead.
Catalogue launches, assistant sessions, recordings and direct
`desk` or `run` commands remain single-session.

```sh
# Create a writable clone, then review and start it.
./fission create /path/to/offline.img Lab.fission
./fission open Lab.fission

# Create a blank disk, boot an installer, then boot the installed guest.
./fission create /path/to/install.iso Test.fission --capacity 16
./fission desk Test.fission --cdrom /path/to/install.iso --window
./fission open Test.fission

# Install onto a new VirtIO disk and reopen without the disc.
./fission create /path/to/install.iso Lab-VM.fission --disk-format qcow2 --capacity 16
./fission desk Lab-VM.fission --cdrom /path/to/install.iso --window
./fission open Lab-VM.fission
```

`create` never boots a guest. For an ISO, it accepts 1 to 256 whole GiB
and an optional `--disk-format raw` or `--disk-format qcow2`. Copies
retain their original format and capacity up to 256 GiB. A sparse disk
grows as the guest writes. Leave enough free space on the host. Only one
Fission process may hold a machine for setup or use. Back up the folder
while powered off. Keep the folders and files owned by your account with
modes 0700 and 0600 respectively.

### Remember machine settings

In a saved machine's setup, adjust memory, processors and acceleration.
Choose **Save defaults** or press **D** to keep these values for future
boots. Choose **Reset defaults** or press **R** to return to the media
profile. Both actions take effect immediately without starting a guest.
Other edits apply to the next boot only. **Esc** drops unsaved edits.

When creating a machine, turn on **Save defaults** before **Save and start**
to keep the resources you chose for installation. The switch starts off.
This is useful when the installed guest needs more memory than the default
raw disk profile.

```sh
# Review, change and check the saved resources without booting.
./fission configure Lab.fission
./fission configure Lab.fission --memory 1024 --cpus 2 --accel auto
./fission inspect Lab.fission

# Use one processor for just this boot, then reset the saved defaults.
./fission run Lab.fission --cpus 1
./fission configure Lab.fission --reset
```

`configure` updates only the specified fields. It saves a concrete memory
size and CPU count together with the acceleration preference. **KVM**
in setup saves `auto`, which prefers KVM and uses TCG when KVM is unavailable.
Selecting **TCG** saves software emulation. On a software-only host the
disabled switch preserves your existing preference.

`inspect`, `run`, `desk` and `verify` inherit saved values. Explicit flags
override only that invocation. For example, `--memory auto` uses the media
profile's memory while preserving your CPU and acceleration choices.

Fission keeps these defaults in a private `preferences` folder inside each
machine. Keep it with the disk when moving the machine. A disk snapshot
omits the folder, so a restored machine starts with profile defaults.
Console visibility, theme, attached ISOs and approvals stay session-only.

### Power off a saved guest

Shut down inside the guest when possible. Otherwise select **Power** or
press **Q**, then **Shut down**. Fission signals the virtual power button
and waits for the guest to exit. If it ignores the request, Fission leaves
it running. **Force power off instead** or **F** opens a separate warning.
Only a person can confirm **Force off**. A paused guest needs to resume to
handle a power request, so its power dialog offers only the forced option.
**Forced shutdown risks unsaved work and disk corruption.**

## Take and restore a snapshot

1. Shut down normally inside the guest. Reopen the saved machine in
   Fission and stay in setup. Choose **Snapshot** or press **B**.
2. Save the copy outside the machine folder. Fission adds
   `.fission-snapshot` to its name. Wait for **Snapshot saved** before
   moving the folder. The machine remains powered off.
3. To recover, open **snapshot.fission** inside the snapshot folder.
   Choose **Check disk** or press **C** to verify the disk and any saved
   UEFI settings against their recorded SHA-256 checksums. This step can
   take time on large disks.
4. Choose **Restore** or press **R** and give the recovered machine a
   new name. Fission verifies the copy again before saving it. Review
   the settings and choose **Start guest** when ready.

You can also do each disk operation from the Linux command line with
Python alone. These three commands never start QEMU.

```sh
./fission snapshot Lab.fission Before-upgrade.fission-snapshot
./fission check-snapshot Before-upgrade.fission-snapshot
./fission restore Before-upgrade.fission-snapshot Recovered.fission
```

The original, snapshot and restored machine are independent. Keep each
folder intact, with owner-only permissions. Allow enough free space for
each copy. A snapshot preserves any filesystem damage already present
when the guest powered off. Checksums detect accidental changes. Anyone
able to replace the files and descriptor can change the checksums too.
Only restore snapshots from trusted sources.

Use a version of Fission that supports v2 to open backups containing UEFI
settings. The CLI reports `uefi_variables_bytes` for those backups. The
`sha256` field always refers to the disk. Machines without a store still
produce v1 backups. Neither format saves running memory, host resource
defaults or approvals.

## Back up a disk to a USB drive

1. Shut the guest down normally. In Fission, open **machine.fission**
   or **snapshot.fission** and choose **Archive** (**E**) in setup.
2. Choose a new filename on the mounted drive. Fission adds
   `.fission-archive` if needed. If others could read the file, confirm
   **Save unencrypted copy** only on a trusted drive. Cancel leaves
   the disk in setup. Wait for **Archive saved and verified**.
3. Open the archive in Fission. **Check disk** (**C**) verifies all
   checksums without saving another disk. Compare the recorded disk
   SHA-256 with a trusted value if you have one.
4. Choose **Restore** (**R**) and a new name on a private Linux filesystem.
   Fission suggests your home folder and verifies the copy again. Review
   settings before choosing **Start guest**. You can cancel setup to
   leave the recovered machine powered off.

You can also use the Linux CLI. Close the source's setup window first
to release the disk lock.

```sh
./fission archive Lab.fission /mnt/backup/Lab.fission-archive
./fission check-archive /mnt/backup/Lab.fission-archive
./fission restore-archive /mnt/backup/Lab.fission-archive Recovered.fission
./fission open Recovered.fission
```

**The archive is unencrypted.** Anyone who can read it can access
the disk and any saved UEFI settings. The CLI stops before writing
these contents to a shared file by default. For a trusted
exFAT drive where you accept that others can read the file, use
`./fission archive --allow-shared Lab.fission /mnt/backup/Lab.fission-archive`.
This option applies only to the archive. Keep running machines, ordinary
snapshots and private settings on a filesystem with Unix permissions.

The first three commands require only the launcher and Python. They
never boot a guest. You can replace `Lab.fission` with a
`.fission-snapshot` directory. Checking verifies the compressed file,
the decompressed disk and any saved UEFI settings using SHA-256
without saving a second disk. Restore checks the new files again and
applies the destination folder's limit to its full virtual capacity.
Keep the source until you have checked your copy and tested recovery.
Only restore trusted files. The checksum cannot authenticate the sender.

## Manage folder storage

Choose **Usage** on a saved machine or **Folder usage** on a snapshot (**U**).
The page shows how much virtual disk capacity the machines and snapshots
use in that folder. It also shows how much physical space the filesystem
has left. These numbers can differ substantially for sparse disks.
A trailing `+` means smaller units remain. Use `--json` for exact bytes.

Limits start **Off**. Use **−** or **+** (or **[** and **]**) to step
through common sizes. Press **0** to turn the limit off. Choose **Apply**
(**A**) to save the change or **Back** (**Esc**) to leave it unchanged.
Neither action starts the guest. Only the operator can change the limit.

Use the CLI for any whole number from 1 to 65,536 GiB. These commands
work offline with Python alone. Choose an existing folder you own.

```sh
./fission storage ./Machines
./fission storage ./Machines --limit 24
./fission --json storage ./Machines
./fission storage ./Machines --clear
```

For example, an 8 GiB sparse machine and a snapshot of it count as
16 GiB. Under a 24 GiB limit you can restore one more 8 GiB copy there.
The limit covers direct children only. Each subfolder is independent.
Fission checks the destination before it creates a machine, takes a
snapshot or restores a copy. If another copy is in progress, retry after
it finishes.

The limit controls what Fission adds. It reserves no physical space.
Moving disks into the folder yourself can put it over the limit.
Existing machines still run. Move a powered-off bundle elsewhere,
increase the limit or choose another destination for the next copy.
Clearing the limit leaves all machines and snapshots intact.

## Use a personal catalogue

The [Linux desktop build](seed.md#stage-the-linux-application) can remember
the exact build you reviewed and show its two Lambda cards before setup.
This is optional. The ordinary **Fission** launcher still opens setup
directly. Start with an unpacked build you already trust.

From inside the unpacked `Fission` folder, choose a new directory outside
the package. Initialize it once and review the proposed registration.

```sh
store="$HOME/Fission cards"
bin/fission cards init "$store"
bin/fission cards plan "$store"
```

Check the proposed revision and package fingerprint. Copy the separate
**Review digest** into the next command in place of `REVIEW_DIGEST`.

```sh
bin/fission cards apply "$store" --approve REVIEW_DIGEST
bin/fission cards list "$store"
bin/fission cards list "$store" --search pause
bin/fission cards open "$store"
```

The list shows the profile, overview and both guest cards. Searching for
`pause` finds Guest lifecycle. Check the revision and build fingerprint
in Guest Overview, then choose how to find your guest.

- **Machine library** (**L**) opens a folder picker. Choose the folder
  containing your machines, snapshots, archives or ISOs, then select a row to
  review it. **Esc** in setup returns to the library.
- **Open image** (**O**) opens the file picker. **Esc** in the overview
  or either picker cancels the launch.

Only **Start** in setup boots a guest. Passing an image after `"$store"`
or using `cards open --assistant MODEL.gguf "$store" IMAGE` keeps the
single-image **Open overview** (**O**) route.

Moving the whole package preserves its fingerprint. For a changed build,
review a fresh plan from that build before applying it. To remove the
registration, use `cards plan "$store" --withdraw` and
`cards apply "$store" --withdraw --approve REVIEW_DIGEST` with the new
digest. Withdrawal blocks future catalogue launches. A guest that is
already running stays under your control.

If you opened the guest with `cards open --assistant`, withdrawing or
replacing the registration disconnects that window’s assistant. Fission
also checks the installed files before acting. A pending suggestion is
cancelled. If you already clicked **Allow once** and the final check fails,
history shows **Blocked**. Reinstalling the same build cannot revive the
old request. Open a fresh session to use the assistant again.

If disconnection interrupts a draft, Fission clears the text. Press **Esc**
before using keyboard shortcuts again. The on-screen controls still work.
Direct launches outside the catalogue are unaffected.

The catalogue belongs to your Linux account. It records a build fingerprint
and revision. It cannot verify who published the software, install cards
into the system desktop or grant any guest permissions.

### Launch from Lambda Reactor

After applying the registration above, run this from the unpacked
`Fission` folder to add **Fission Guest Overview** to your Linux menu.

```sh
bin/fission cards pin "$store"
```

Current nested Lambda desktops refresh the menu while running. Press
**R**, search for **Fission Guest Overview** or **qemu**, and open the
Fission entry. Older versions may need a desktop restart and a search
by name. Review the build, then press **L** for the machine library
or **O** for a single image. The shortcut remembers no guest or folder.

This shortcut is optional. It leaves the regular **Fission** launcher,
file associations and guest permissions alone. It uses Lambda's
`watch-applications` helper and the system Python GIO bindings on Linux.
The direct Anomalous guest does not yet offer this integration.

To remove the shortcut, run this from the same build.

```sh
bin/fission cards unpin "$store"
```

Unpin before moving the build or catalogue. Unpinning leaves the
registration and running guests intact. Withdrawal also works while
pinned, but the shortcut will refuse to open. After replacing or
reinstalling a registration, unpin the old entry and pin the reviewed
one again. Fission never overwrites a conflicting entry.

The shortcut is `org.anomalous.fission.cards.desktop` in the
`applications` directory under `XDG_DATA_HOME` (normally
`~/.local/share`). The package path can contain spaces. Avoid `%`
and `=` in the package path when using the menu.

## Host requirements

Use an x86-64 Linux host with Python 3.10+ and QEMU system x86-64 with
seccomp. The packaged desktop targets Ubuntu 24.04-class hosts with Bash,
GTK support for QEMU, Zenity, SDL 2.26+, Pango, Cairo, GLib, libstdc++
and a Wayland or X11 session. The package includes native Ny executables
for the planner, settings, approvals, catalogue and display. No SDK installation
is required. The archive includes no guest images or model weights.

UEFI requires the host's `OVMF_CODE_4M.fd` and `OVMF_VARS_4M.fd`
in `/usr/share/OVMF`. On Ubuntu these files ship in the `ovmf` package.
Check the `ovmf` field in `./fission --json status`. BIOS boots work
without those files. If the firmware check fails, setup keeps your edits
so you can choose another image or switch to BIOS on compatible media.

For a source checkout, add a
[NIL Framework](https://github.com/exec-software/exec-nilf)
SDK. [Build it with the pinned source units](seed.md#build-the-nil-sdk)
or use an installed SDK. Set `NIL_SDK` to the directory containing the
`nilbuild`, `nilcompiler`, `nilinterpreter` and `niltest` executables
alongside `nilstd/prelude.ny`. For a framework checkout named `exec-nilf`,
this is normally `exec-nilf/sdk`. The launcher also recognizes an installed
SDK under `.execute/djinn-runtime/nil-sdk/bin` or on `PATH`.
Reading or saving customized defaults from a source checkout also requires
[Dimension with portable settings](seed.md#build-the-lambda-window).

## Check the host

The [Ny command-line tool](code/main.ny) and the headless Dimension
interface share one [status function](code/fission.ny). It describes
what this build supports. You can run it with the SDK alone, without a
guest image or hypervisor.

```sh
git clone https://github.com/exec-software/exec-anomalous-reliquary-fission.git
cd exec-anomalous-reliquary-fission
./setup.sh
"$NIL_SDK/nilbuild" run --project nil.project.nildata --sdk "$NIL_SDK"
```

The last line is the same on machines with and without hardware virtualization.

```text
Fission supports disposable and saved x86-64 machines. Use fission status to check the Linux host.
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
| `powerdown` | Send an ACPI shutdown request to a running saved guest. |
| `shutdown` | Cut power immediately. Disposable changes disappear. Saved disk writes remain. |

Closing standard input also cuts power. When using `powerdown`, keep
the input stream open until the guest exits. An accepted request alone
cannot confirm that the guest has stopped.

## Manage a guest in Lambda

Use the [desktop development setup](seed.md#build-the-lambda-window) or
the packaged `bin/fission`. The direct `desk` command starts the chosen
guest immediately. Use `open` for the setup screen. The terminal commands
above still work with the flat SDK alone.

```sh
./fission desk /path/to/live.iso --window
```

The Lambda window shows the guest profile, observed state, resources and
session controls. `--window` adds a separate GTK guest console for
interactive use. Press **P** to pause or resume and **T** to
switch themes. **Q** or closing the control window opens the power dialog.
**Esc** cancels it. Saved guests disable the GTK console's close action.
Terminating the launcher or QEMU can still cause sudden power loss.

**VM running** means QEMU is running. **Guest report** shows what the
guest has announced over its serial port. Anomalous can report **Boot
ready**, **Shell ready**, **Desktop ready** or **Workspace frame**.
**None received** is normal for guests that do not send these events.
**Kernel halted** stays visible for the rest of that VM session. You
can still view the screen, pause the VM or end the session. Reports
are advisory and never grant control.

### View the guest screen

Select **View screen** or press **V** to see a still of a running or
paused guest, even without `--window`. **R** captures another still.
The number and local capture time show when it changed. Older NIL
Display builds omit this feature.

While the guest runs, press **A** or choose **Auto refresh** to watch
boot progress. Press **A** again to **Freeze** the image. The guest keeps
running. Press **Esc** or choose **Back** to stop watching, clear the image
and return to the controls. **P** on the controls pauses the guest.

Auto refresh waits for the window to show the previous frame. It normally
captures up to four frames per second. **Live move** and **Live drag** can
request an earlier frame after moving the cursor. If the display reports suspension or stops
confirming frames, automatic refresh stops. Reopen the viewer to start again.

The viewer starts read-only. Fission keeps the image in the private
session directory while you view it. The assistant cannot open the viewer,
read the image or send mouse events. The request pipe declines proposals
while the viewer is open. Finish or dismiss a pending review before viewing.

### Stream in the desk

Choose **Local stream** in setup or run `./fission desk IMAGE --stream`.
After starting the guest, press **V** to review a still. Press **A** to
start streaming. The header reads **Streaming locally**. Press **A**
again to disconnect and freeze the last image, or **Esc** to return
to the controls. Keyboard and pointer input still require a separate
selection. Paused guests use stills.

The stream runs over a private connection to this QEMU process. It
does not listen on a port or expose a remote control service. Each new
frame waits for the desk to display the previous one. If the stream
stalls or sends an unusable image, **Using stills** indicates the desk
has switched to ordinary automatic refresh for the rest of the session.
Streaming requires a Linux QEMU build with VNC support. If startup
fails, select **Desk preview** instead. The separate GTK window and
`--stream` are mutually exclusive.

### Navigate a guest menu

During **Auto refresh**, choose **Guest keys** or press **K**. Click
**Up**, **Down**, **Left**, **Right**, **Esc** or **Enter** to send one
key to the running guest. Check the menu before clicking. **Enter** can
confirm changes to a saved disk. Wait for a fresh frame between taps.
**Sent** means QEMU accepted the key. Check the guest's response on screen.

In **Guest keys**, your keyboard stays with Fission. The on-screen **Esc** button
sends Escape to the guest. Pressing **Esc** on your keyboard closes the
viewer. Choose **Done** or press **K** to return to read-only watching.

### Type in the guest

Press **V**, then **A** and click **Type in guest**. Wait for
**Connected**. You can now type a command such as
`help` and press **Enter**. Fission shortcuts like **P** and **Q**
go to the guest as letters. The button appears only on a display that
reports keyboard focus.

Press **Esc** or click **Stop typing** to return to read-only watching.
Switching windows releases the keyboard, even if you switch right back.
If a key is refused or the screen falls behind, typing stops. Check
what reached the guest before you click **Type in guest** again. After
an interruption, a click or **Esc** restores Fission shortcuts.

Standard typing sends individual keys using a US keyboard map. It supports
Shift, punctuation, arrows, Tab, Backspace and Enter. The guest applies
its own layout and lock settings. A guest can display or save what you type.

#### Use the guest keyboard layout

If letters come out swapped, choose **Physical keys** after connecting
the keyboard. Wait for **Sending key positions** before typing. The
guest now interprets the position of each key. For example, the sixth
letter key to the right of Tab produces Y in a US guest and Z in a
German guest, regardless of the host layout. This leaves the guest's
keyboard settings unchanged.

Physical keys supports the extra ISO key next to left Shift. Earlier
display providers omit **Physical keys**. An unsupported key such as a
function key stops typing. Use the separate GTK console for Ctrl, left
Alt, Meta or held-key repeats. Enable [clipboard sharing](#integrate-a-linux-desktop)
to copy text between desktops.

#### Type accented letters

If the **guest** uses US International with dead keys, choose **US Intl**
after **Type in guest**. Wait for **Accented text**. Type an accented
letter as you normally would on the host. For example, on a US
International host, press the apostrophe key and then **E** to type
`é`. Fission sends the guest its own accent and letter together. On
a plain US guest you would see `'e` instead.

This mode accepts printable ASCII and the following letters in both
cases. To type an apostrophe on a US International host, follow it
with **Space**.

    á é í ó ú ý    à è ì ò ù    â ê î ô û    ã ñ õ    ä ë ï ö ü ÿ

Choose **Standard keys** for Enter, Backspace, Tab and navigation.
**Esc** releases the keyboard. If your input method submits several
characters together or a character outside this list, typing stops.
Only displays that can deliver and reset committed text offer **US Intl**.
Fission leaves both keyboard layouts unchanged.

#### Type with AltGr

If the guest uses Right Alt for text, click **Enable AltGr** in
**Physical keys**. Wait for **AltGr enabled**, then hold Right Alt and
press a letter, number or punctuation key. You can also hold Shift.
On a German guest layout, Right Alt with Q types `@` and Right Alt
with E types `€`. Other guests may run shortcuts instead.

Fission sends a complete press and release for each combination. You
can keep holding Right Alt for the next character. Ctrl with left Alt
doesn't substitute for Right Alt. Click **Disable AltGr** to keep typing
by position, or press **Esc** to stop. Reconnecting always starts in
standard mode with AltGr off.

### Use the guest mouse

In a separate window with **Tablet**, use the mouse directly over the guest.
For desk controls select **Relative** before boot or use the desk without a
separate window. During **Auto refresh**, choose **Trackpad**. Wait for **Ready**. Drag
anywhere inside the screen and release to move the guest cursor. The
line shows the direction and length of your stroke. You can use several
strokes to reach a distant control.

Check the cursor in the guest, then choose **Left click** or **Right click**
below the screen. Tapping the image itself has no effect. After each
action, wait for a new frame. The guest controls acceleration and may
ignore input while starting up.

To scroll, place the guest cursor over a list or document. Turn the wheel
over the preview or choose **Up** or **Down** beside **Scroll one step**.
Each action sends one notch. Wait for the next frame before scrolling
again. A fast burst can lose steps. A wheel turn during a drag or click
cancels both actions. If the hint says **Use Up or Down to scroll**,
your display supports only the on-screen controls for scrolling.

**Sent scroll** means QEMU accepted the input. The guest needs a
wheel-capable mouse driver and an application that responds to it.
The tested Lambda desktop did not scroll its dashboard.

To steer while watching the cursor, choose **Live move** in **Trackpad**.
Wait for **Ready**, then hold the left button and drag inside the preview.
Watch the guest cursor as you adjust your stroke. The line shows your
local movement. Keep holding until the cursor reaches the target.
Releasing drops any movement still waiting for the next frame.

Live move sends motion only. Choose **Switch to trackpad** to click,
scroll or drag an object.

To move an object, first position the **guest cursor** over it. Choose
**Drag once** and wait for **Ready**. Hold the left button anywhere in
the preview and draw a stroke in the direction you want to move. The
line is local. When you release, Fission sends a left press, a single
relative move and a release, then returns to **Trackpad**. A drag moves
half as far as an ordinary trackpad stroke. A tap sends nothing.

Leaving the preview, turning the wheel or pressing a second button
cancels an unfinished **Drag once** stroke. **Cancel drag** returns to **Trackpad**.

To correct the destination as you go, choose **Live drag** in the
**Drag once** row. Wait for **Ready**, then hold the left button inside
the preview and move. The first movement presses the guest button.
Watch the object, adjust your direction and release when it reaches
the target. Fission drops the object at the last movement sent and
returns to **Trackpad**. A tap has no effect.

Leaving the preview, turning the wheel, pressing another button or
resizing the window ends a live drag. The guest button also comes up
after 15 seconds, even if you keep moving. Stopping a drag cannot undo
changes the guest has already made.

After either kind of drop, check the guest before trying again. **Sent drag** means
QEMU accepted the gesture. A busy guest can miss input. If the movement
failed after the press, the guest may have received a click. If Fission
loses contact with QEMU or cannot confirm release, it ends the session.

Press **Esc** or choose **Done** to return to read-only watching.
Switching windows also ends mouse input. Older display providers omit
the trackpad. Use the separate GTK console for drawing along a path
or timed button holds.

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
   after 30 seconds. Approved shutdown discards a temporary session.
   On a saved machine it only sends a power request to a running guest.

The four actions are pause, resume, status and shutdown. Status appears
only in your window. The classifier receives your words and fixed examples.
It has no access to the console, guest disk, status or controls. **Esc**
also cancels a pending model run. The text field currently supports up to
96 characters using Latin letters, digits, spaces and basic punctuation.

### Keep a private assistant history

Recording is optional and off by default. To keep a record for one session,
choose a new file in a private directory you own. The following example
uses the packaged launcher from inside the unpacked Fission folder.

```sh
mkdir -m 700 "$HOME/Fission reviews"
record="$HOME/Fission reviews/first-session"
bin/fission open --assistant /path/to/model.gguf --record "$record"
bin/fission history "$record" --window
```

Use a different filename for each session. You can also add `--record FILE`
to `cards open` with a local model or to `desk` with a model or request
pipe. Existing files are never replaced. The history window takes a snapshot
when opened, including during a live review. **O** shows older rows, **N**
shows newer ones, **T** changes theme and **Esc** closes the window.

Each row records one assistant proposal. The left side identifies its UTC
time, action and guest generation. The right side separates the person’s
decision from the guest result.

| Guest result | Meaning |
| --- | --- |
| No action | The review is pending or ended without approval. |
| Blocked | The operator approved, but admission or a final check refused the action. |
| Unconfirmed | An approval was recorded without a final result. Check the guest before retrying. |
| Completed | The provider confirmed the action. A status read omits the returned state. |
| Power request sent | The saved guest received an ACPI request. It may still be running. |

Use `bin/fission history "$record"` for a terminal table or
`bin/fission --json history "$record"` for structured rows in review order.
These include the public Dimension tag when the worker verified a receipt.
The tag cannot authorize another action.

The file contains a guest alias and request source. It omits prompts, media
paths, model names, private session identifiers and the guest's response.
Manual controls and text that never reaches review are outside its scope.
At 256 reviews or if a write fails, Fission blocks additional assistant
actions and keeps manual control available. The file belongs to the local
operator, who can edit or remove it. It provides no proof of identity.

### Review requests from another local program

Requests are off by default. A trusted local harness can open
`./fission --json desk IMAGE --requests` with an anonymous stdin pipe.
Keep the writer open, send one ASCII line ending in LF and wait for the
receipt before sending another. Use `status`, `pause`, `resume` or
`shutdown` for lifecycle requests. The caller cannot boot a guest or
select a target.

While the guest runs and the desk shows its controls, the pipe also
accepts `key-up`, `key-down`, `key-left`, `key-right`, `key-esc` and
`key-enter`. Check the active prompt before approving. **Enter can confirm
a destructive action.** Each approval sends one tap. The guest can ignore
it. The pipe cannot type arbitrary text, read pixels, exchange clipboard
contents or change console settings. The offline model retains its four
original proposals.

Every request, including a status read, needs a new **Allow once** click.
The question names the guest, generation and effect. **Deny**, **Esc** or
30 seconds without approval leaves the guest alone. Disconnecting cancels
the outstanding request and keeps the operator window open.

| Example receipt | Meaning |
| --- | --- |
| `{"event":"completed","action":"pause"}` | QEMU confirmed the pause. |
| `{"event":"completed","action":"key-down"}` | QEMU accepted one Down arrow tap. |
| `{"event":"completed","action":"status","state":"paused"}` | The operator approved sharing the current state. |
| `{"event":"requested","action":"shutdown"}` | A saved guest received a power request. It may still be running. |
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
| Raw disk with a boot signature | Anomalous, Q35 | 256 MiB | 1 |
| Standalone qcow2 base | Lambda, virtio disk and graphics | 2048 MiB | 2 |
| ISO 9660 with a BIOS default or supported EFI El Torito entry | Read-only CD, Q35 | 512 MiB | 1 |

An attached ISO uses the saved disk's controller and graphics. A new
installation from graphical setup uses the memory and processor counts
you reviewed. Choose **Save defaults** to keep those values when you
reopen the machine.

Memory ranges from 64 to 16384 MiB and CPU count from 1 to 8.
`--accel auto` prefers KVM when accessible. Use `--accel tcg` to test
software emulation. An explicit `--accel kvm` fails if KVM is unavailable.

No guest network, shared folders or monitor listener are configured.
Fission rejects devices, final-component symlinks, backing chains and
unsupported qcow2 features. Use a standalone base such as `system.qcow2`,
never an active desktop disk.

Fission keeps the selected image open. Replacing the filename cannot
redirect the boot. If Fission detects an edit when you press **Start**,
it asks you to choose the image again. If an attached installer changed,
Fission ejects it and returns to setup. Review the disk and attach the ISO
again before installing. Fission never starts the saved disk automatically.

The checks cover file identity, size, modification time and boot format.
They cannot guarantee that every byte stayed unchanged. Keep other
writers away from the image throughout the session. The temporary overlay
has a 2 GiB file limit. This developer build is unsuitable for hostile
images or multi-tenant hosting.

## Verify a boot

```sh
mkdir -p captures
./fission --json verify ../exec-anomalous/build/anomalous.img \
  --expect-event bootstrap_shell.ready --timeout 15 --capture captures/shell.png
```

`verify` observes a running guest, pauses it, optionally saves a frame,
resumes it and immediately powers it off. **Use only a throwaway machine
for this check.** When given a saved machine, guest writes persist.
Use `inspect` for a check without booting. Without `--expect-event`,
`verify` tests the VM lifecycle only. For Workspace, request
`workspace_service.frame_presented` to wait for the first frame.
An early `boot.ready` alone cannot establish shell or desktop readiness.

With `--expect-event`, both `run` and `verify` stop waiting if the guest
reports a fatal kernel halt before the requested event. You can explicitly
request the exception event itself. After a match, `verify` continues to
check for a reported halt through the settling period and pause before
capture. A guest can misreport its state or fail later.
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
function as the CLI. Private guest status, lifecycle and navigation actions have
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
