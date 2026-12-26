# Fission roadmap

## Hosted development build · v1-rc.1

- A foreground session boots a BIOS ISO, a raw disk or a standalone qcow2
  image. Ny plans resources and validates guest state changes.
- The provider supports inspection, pause, resume, display capture and
  immediate shutdown. It verifies state through QMP and reaps the child.
- Tested the Anomalous bootstrap shell on KVM and TCG, the Debian-hosted
  Lambda Monitor desktop on KVM and Memtest86+ from a BIOS ISO on KVM.
  The three source hashes were unchanged after these runs.
- Dimension discovers the host summary, private status query and lifecycle
  operations. Hosted test approvals exercise the declaration without
  dispatching guest operations.

## Remaining release work

1. **Bind an authorized session.** Authenticate a person and an assistant
   separately. Exercise one-use approvals against a specific live guest.
   Prove that revocation, replay and guest replacement prevent execution.
2. **Build the Lambda controls.** Show live status and the guest console.
   Keep private state behind its own grant. Route both operator and
   assistant requests through the same authorization checks.
3. **Add durable guest storage.** Support explicit disk creation, clean guest
   shutdown, recovery and storage quotas. Keep disposable runs available.
4. **Ship on Anomalous.** Replace the Linux development adapter with a native
   provider, sign a Reliquary and verify normal installation and execution.
