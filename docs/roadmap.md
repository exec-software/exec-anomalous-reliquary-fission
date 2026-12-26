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

## Remaining release work

1. **Bind real identities.** Replace the local caller roles with trusted
   Anomalous person and assistant sessions, revocable guest and media
   handles, and receipts that disclose no guest state. Connect a model
   only through that boundary.
2. **Install into Lambda.** Package the two cards for the desktop catalogue.
   Host the guest console inside the application once the display provider
   supports foreign content. Publish and pin compatible SDK revisions.
3. **Add durable guest storage.** Support explicit disk creation, clean guest
   shutdown, recovery and storage quotas. Keep disposable runs available.
4. **Ship on Anomalous.** Replace the Linux development adapter with a native
   provider, sign a Reliquary and verify normal installation and execution.
