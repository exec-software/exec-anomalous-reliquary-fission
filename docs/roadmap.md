# Fission roadmap

## Current scaffold

The Ny command line reports hosting availability. The Anomalous Dimension
preview discovers the same operation from a package declaration and checks
the action's arguments, result type and permissions before calling it.
Neither path starts a guest.

## Work toward the first release

- **Host a guest.** Choose the first virtualization backend. Boot an isolated
  test guest, observe its state, then stop it and verify that the host
  releases its resources.
- **Share control.** Expose the guest lifecycle through the application kit.
  Exercise the same operations as a person and as an embedded assistant.
  Verify that denied actions leave the guest unchanged.
- **Ship on Anomalous.** Build a signed Reliquary and verify installation,
  launch and shutdown on the operating system.

The backend, guest format and assistant runtime remain open decisions.
