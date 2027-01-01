# Fission roadmap

## Hosted development build · v1-rc.1

- A foreground session boots a BIOS or UEFI ISO, a raw disk or a standalone qcow2
  image. Ny plans resources and validates guest state changes.
- The provider supports inspection, pause, resume, display capture and
  immediate shutdown. It verifies state through QMP and reaps the child.
- Tested the Anomalous bootstrap shell on KVM and TCG, the Debian-hosted
  Lambda Monitor desktop on KVM and Memtest86+ from a BIOS ISO on KVM.
  The three source hashes were unchanged after these runs.
- Dimension projects guest status and lifecycle into a Lambda window.
  The host summary stays headless. The optional GTK console is separate.
- The operator can review requests from one local pipe. A private
  Dimension worker consumes one approval for one guest action. Verified
  pause, status, denied resume, resume and shutdown on an Anomalous guest.
  A disconnected caller or expired shutdown left the test guest running.
- The Ny desk accepts typed requests for four guest actions using an
  optional offline classifier. It requires one click per action and keeps
  approved status results in the operator window. The model never receives
  guest state. Tested all four proposal types with Qwen3-0.6B on KVM.
- Dimension binds each decision to a private provider incarnation and
  verifies a state-free decision receipt before revocation. Both Lambda
  cards are searchable in the SDK catalogue by VM and operation.

- A GTK file picker opens the native Ny setup screen. The operator can
  change the image, adjust memory and processors, select KVM or TCG and
  toggle a separate guest window. Cancelling leaves QEMU unstarted.
- The Linux desktop build stages the native planner, Dimension worker
  and Lambda display in a movable directory with an icon and desktop
  entry. Verified the relocated package without an SDK, including a real
  approval, offline inference, cancellation and disposal.

- Private saved machines clone raw or standalone qcow2 media or receive
  a new 1–256 GiB sparse disk for ISO installation. Verified guest-written
  bytes across independent TCG boots with the original media removed.
  Ordinary image launches remain disposable.
- Saved machines accept an ACPI power request from an approved caller.
  Verified a guest acknowledgment, an ignored request and a separate
  operator-only force decision. Rebooted copies of Anomalous and Lambda
  on KVM. Lambda shut down in response to ACPI and passed a qcow2 check.
- The CLI and Ny setup window capture offline disk snapshots, check
  SHA-256 and restore into a new machine. Verified raw and qcow2 rollback
  inside independent TCG guests and restored an Anomalous disk graphically.
- [Portable archives](adr/0031-portable-archives.md) carry an offline
  disk in one compressed file on removable storage. Recovery verifies
  a new private machine under the existing folder limit. Verified
  raw and qcow2 transfers through an exFAT USB drive. A mostly empty
  1 GiB BIOS test disk used less than 5 MiB in transit.
- [Desktop archive recovery](adr/0032-desktop-archives.md) keeps the
  reviewed disk locked and asks before exporting to shared storage.
  Tested cancellation and export of both a machine and a snapshot
  on exFAT. Recovery returned to a powered-off copy in setup.
- The [machine library](adr/0033-machine-library.md) lists one folder
  on the desktop and in the CLI. Tested filtering, paging, locked items
  and return from setup on a removable ext4 volume. The pinned NIL SDK
  needs indexed traversal for this vector field. A newer NIL compiler
  handles the direct loop on both the VM and native paths.
- Dimension's Studio palette lists the profile, layout and both guest
  cards. Its native and interpreted tests place the two cards together
  in a compatible tile and reject stale and partial placements.
- Ny setup and the CLI can remember memory, processor count and
  acceleration in a separate Dimension settings store for each machine.
  Verified QEMU resource arguments, one-boot overrides, recovery isolation
  and reset. No settings operation starts a guest. The native worker and
  interpreted source build share Dimension's portable settings format.

- The Ny desktop and offline CLI report virtual disk capacity and free
  filesystem space. An optional [folder limit](adr/0013-folder-storage.md)
  covers new machines, snapshots and restores. Verified exact fits,
  concurrent requests, over-limit moves and a refused desktop snapshot
  without starting a guest.

- The [personal catalogue](adr/0014-card-catalogue.md) records a reviewed
  Linux build, searches four public commands and opens both Lambda cards.
  Verified relocation and cancellation. Withdrawing the registration
  during setup stopped launch before QEMU. A fresh registration booted
  a disposable guest under TCG.

- A private [assistant history](adr/0015-assistant-history.md) records
  operator decisions, verified Dimension tags and guest outcomes on
  request. Compared seven live reviews with their pipe responses and
  reopened the Ny viewer without a guest. Simulated a write failure on
  each side of dispatch. Manual controls remained available.

- [Catalogue admission](adr/0016-catalogue-admission.md) keeps an active
  local assistant tied to the reviewed build. Withdrew a pending pause
  on a running guest and reinstalled the same build. Manual controls
  still worked and the assistant stayed disconnected. Verified that a
  change after approval blocked the simulated monitor command.

- [Modular NIL Framework](adr/0017-modular-nil-sdk.md) supplies one SDK
  for the planner, workers and Lambda window. Verified all 21 source
  units at their pinned commits. Rendered the window in native and
  interpreted builds and booted a test guest with both generations
  of the project driver.

- [Reviewed boot media](adr/0018-reviewed-media.md) keeps each Linux
  image selection live only while the host holds the file. Verified
  fresh selection after an edit in setup and cancellation before QEMU.
  A disposable disk and an attached ISO changed during planning both
  left their TCG guests in prelaunch. The packaged desktop booted an
  unchanged Anomalous image under KVM and TCG.

- [Fission Guest Overview](adr/0019-reactor-launcher.md) opens a reviewed
  catalogue from the Linux application menu. Verified both cards in
  Lambda's nested native desktop on a private display. Cancelling left
  QEMU unstarted. The application watcher refused the old menu token
  after removal, and reinstalling identical bytes required a fresh pin.

- [Guest screen preview](adr/0020-guest-preview.md) uses NIL Display's
  optional host image slot to show an operator-requested still. The
  packaged Lambda window displayed the Anomalous bootstrap shell without
  a GTK console. A ticking BIOS guest verified color, refresh and pause on
  a private X server. The assistant has no screen operation.

- [Auto refresh and Freeze](adr/0021-guest-watch.md) let the local
  operator watch a running guest. Each new capture waits for the
  previous image to reach the window. Verified changing VGA pixels,
  a held click across a frame change and a complete Anomalous session
  launched through Lambda Reactor.

- [Guest keys](adr/0022-guest-keys.md) let the operator navigate a guest
  menu during Auto refresh. Verified all six scan codes and one BIOS event
  per click. Two on-screen Enter clicks produced two fresh Anomalous
  shell prompts with no separate console. Physical keys stayed local.

- [Type in guest](adr/0023-guest-typing.md) uses the focus and key events
  from [NIL Display #11](https://github.com/exec-software/exec-nilf-display/pull/11).
  The Anomalous bootstrap shell answered `help` inside the Lambda viewer.
  The BIOS test confirmed that Esc and even a brief focus loss stop typing.
  The previous preview provider retains the six menu buttons.

- [Guest trackpad](adr/0024-guest-trackpad.md) uses timing from
  [NIL Display #12](https://github.com/exec-software/exec-nilf-display/pull/12)
  to move the existing PS/2 mouse. A BIOS fixture counted individual
  button transitions. Two strokes and a left click switched the Lambda
  guest to its dark theme without a separate console.

- [Vertical scrolling](adr/0025-guest-scrolling.md) accepts a wheel turn
  over the trackpad or a click on **Up** or **Down**.
  [NIL Display #13](https://github.com/exec-software/exec-nilf-display/pull/13)
  keeps the wheel's modifier keys in event order. The previous trackpad
  provider retains the buttons. A wheel-aware BIOS guest confirmed both
  directions and exact counts. Scrolling over Lambda's theme control
  left it unchanged until a separate click.

- [Live move](adr/0026-live-pointer.md) lets an operator correct a
  stroke while watching the guest cursor. A PS/2 guest reported three
  positions before release and zero button transitions. On Lambda,
  the cursor moved twice during one stroke and stayed put on release.
  Testing the viewer exposed a missing native monotonic clock binding.
  [NIL Compiler #4](https://github.com/exec-software/exec-nilf-compiler/pull/4)
  adds it for Ny and Matrix. Fission still uses the host clock for input
  deadlines and builds with the existing NIL pin at `7666887`.

- [Drag once](adr/0027-guest-drag.md) sends a complete left-button
  gesture on release. The Lambda Memory card moved up 80 pixels. The
  next ordinary stroke moved the cursor 90 pixels and left the card
  in place. Long drags stay within two PS/2 movement packets.

- [Live drag](adr/0028-live-drag.md) lets the operator adjust a drop
  while watching the guest. The first movement presses the left button.
  Releasing ends the drag at the last delivered position. On Lambda,
  the Memory card moved from y=264 to 238, 188 and 213 during a single
  hold. It stayed at 213 after release and a 90-pixel cursor move.

- [Physical keys](adr/0029-physical-keys.md) lets a guest apply its
  own layout to keyboard positions. Standard typing remains available
  on earlier focus-aware displays. [NIL Display #14](https://github.com/exec-software/exec-nilf-display/pull/14)
  exposes keyboard positions alongside host symbols. Tested German and
  French host layouts against a US BIOS and ran `help` in Anomalous.

- [AltGr](adr/0030-guest-altgr.md) can be enabled inside Physical keys.
  Each character carries its own right Alt press and release. The
  guest chooses how to interpret its keyboard layout. Verified the
  press and release bytes for all 49 supported positions with and
  without Shift on both KVM and TCG.

- [Local screen streaming](adr/0034-local-screen-stream.md) delivers
  raw frames over a private socket pair to the hosted desk. Verified
  changing guest pixels, Freeze, restart and isolation from the request
  pipe with a BIOS test guest on a private X display.

- [Composed typing](adr/0035-guest-composition.md) sends a single
  committed character to a US International guest. [NIL Display #16](https://github.com/exec-software/exec-nilf-display/pull/16)
  delivers text events and resets pending accents. All 145 mappings
  matched the system XKB layout. A BIOS fixture received the 22 expected
  strokes and rendered the same 11 characters under TCG and KVM.

- [UEFI boot](adr/0036-uefi-boot.md) supports EFI-only installers and
  an explicit choice on dual discs or guest disks. The default on dual
  media remains BIOS. The two boot entries in a generated ISO emitted
  distinct readiness events on TCG and KVM.

- [NIL Display #17](https://github.com/exec-software/exec-nilf-display/pull/17)
  fixes an X11 shutdown race seen when leaving setup with Escape.
  Verified that returning from machine, snapshot and archive settings
  preserves the selected library page and filter.

- [Saved UEFI variables](adr/0037-saved-uefi-variables.md) keep boot
  entries with each machine and select UEFI again on reopening. An
  EFI guest wrote a marker, booted a separate installer and read the
  marker after ejection. Temporary guests and disk-only restores start
  fresh. Secure Boot remains future work.

- [UEFI recovery](adr/0038-uefi-recovery.md) preserves private boot
  entries alongside the disk. A disposable guest read its saved variable
  after restoring a snapshot, a direct archive and an archive of that
  snapshot on TCG and KVM. Disk-only backups remain readable.

- [ISO installation on qcow2](adr/0039-qcow2-installation.md) adds
  blank VirtIO disks and read-only recovery discs for saved qcow2
  machines. A BIOS installer wrote two sectors and booted without the
  disc. A UEFI recovery disc started before an existing disk and the
  next disk boot found its saved variable. Both TCG and KVM passed.

- [Return from an installer](adr/0040-installer-return.md) brings the
  operator back to the locked disk in setup after a clean guest exit.
  An Alpine Linux 3.25.1 Extended installation on KVM returned with the
  ISO detached and its saved UEFI settings intact. After a separate
  Start the guest mounted its root and EFI filesystems from VirtIO.
  The BIOS desktop test verifies a fresh guest and a disk readback.

- [Browse from Reactor](adr/0041-catalogue-library.md) gives the reviewed
  Guest Overview a machine library alongside the image picker. The host
  keeps the same catalogue registration through folder selection, setup
  and Start. On the running nested Linux desktop, a search for `qemu`
  found a newly pinned entry. Withdrawing the registration in the
  library stopped a separate launch before QEMU. Anomalous Workspace
  reported its first frame on KVM and TCG. Verify guest readiness
  separately from QEMU's running state.

- [Guest reports](adr/0042-guest-reports.md) separate the observed VM
  state from Anomalous boot, shell, desktop and Workspace milestones.
  A fatal halt interrupts a pending readiness check. The desk leaves the
  session available for inspection. The standard shell and Workspace
  images reached their respective milestones on KVM and TCG.

- [Browse ISOs](adr/0043-library-isos.md) shows BIOS and UEFI boot
  choices alongside saved machines and backups. Selecting an installer
  opens the existing setup screen with a read-only disc. Changed media
  requires a fresh selection.
- [Library search](adr/0044-library-search.md) filters displayed names
  across pages, remembers the filter during review and keeps shortcuts
  out of the search field. The host resolves the filtered slot again.
- [Attach a library disc](adr/0045-library-attachment.md) lets you search
  for a recovery ISO while a saved machine stays locked in setup. The
  picker shows firmware support and returns to setup for a separate Start.

- [Separate Linux console](adr/0046-linux-console.md) uses an absolute
  USB tablet by default. A Linux guest rendered on the Radeon through
  VirGL, reported pointer positions without a click and stopped receiving
  motion when the cursor left the window.
- [Reviewed navigation](adr/0047-agent-navigation.md) lets a local agent
  request a single arrow, Escape or Enter press through the existing
  request pipe. The operator reviews every key. A BIOS guest displayed
  all six approved keys in order and no denied key.
- [Linux clipboard](adr/0048-linux-clipboard.md) shares new text with
  a guest running spice-vdagent. It is off by default. X11 or XWayland
  is required on the host. Native Wayland clipboard support remains open.

- [Workstation resources](adr/0049-workstation-resources.md) allow 16 GiB
  of memory, eight virtual CPUs and 256 GiB per disk. Verified a guest
  write and restartable disk at the maximum settings.
- [Android Emulator](adr/0050-android-emulator.md) starts isolated x86_64
  SDK devices. Android 36 reached the home screen and app drawer. Host
  debugging and saved device data remain open.
- [Development hub](adr/0051-development-hub.md) groups images from
  multiple folders. A Windows 11 installer reached Setup on KVM with
  UEFI. A full installation still needs virtual TPM, Secure Boot and
  driver validation. macOS and iOS are reference-only on Linux.

- [Android deployment](adr/0052-android-deployment.md) accepts one
  reviewed, signed APK on a fresh SDK image. The private Android worker
  verifies the installed digest and a successful launcher activity start.
  The hub and command line use the same deployment path.

## Remaining release work

1. **Bind real identities.** Replace the local caller roles with trusted
   Anomalous person and assistant sessions, revocable guest and media
   handles and independently verifiable evidence. Use that boundary
   before accepting requests from a connected assistant service.
2. **Install into the direct Lambda guest.** Add verified Fission
   registration to the installed host, which currently accepts Monitor
   and Signal. The embedded console still needs a native streaming path
   on Anomalous and support for more guest layouts.
3. **Ship on Anomalous.** Replace the Linux development adapter with a native
   provider, sign a Reliquary and verify normal installation and execution.
4. **Complete platform coverage.** Verify a Windows installation and
   restart. Extend Android testing to split packages and app diagnostics. Pair
   with a Mac for macOS virtualization and Xcode simulator or device
   testing, with explicit target selection and revocable access.
