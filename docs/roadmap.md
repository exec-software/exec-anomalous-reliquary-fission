# Fission roadmap

## Hosted development build · v1-rc.1

- A foreground session boots a BIOS ISO, a raw disk or a standalone qcow2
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

## In progress

Add explicit saved machines and ISO installation. Verify guest reads after
a second boot and prove that ordinary images still discard writes.

## Remaining release work

1. **Bind real identities.** Replace the local caller roles with trusted
   Anomalous person and assistant sessions, revocable guest and media
   handles and durable, access-controlled evidence. Use that boundary
   before accepting requests from a connected assistant service.
2. **Install into Lambda.** Package the two cards for the desktop catalogue.
   Host the guest console inside the application once the display provider
   supports foreign content. The installed host accepts Monitor and
   Signal today. Fission still needs a verified host registration.
3. **Add durable guest storage.** Support explicit disk creation, clean guest
   shutdown, recovery and storage quotas. Keep disposable runs available.
4. **Ship on Anomalous.** Replace the Linux development adapter with a native
   provider, sign a Reliquary and verify normal installation and execution.
