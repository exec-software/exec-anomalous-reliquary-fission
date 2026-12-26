# 0007 · Review requests for one guest in a Lambda window

Accepted for the hosted development build on 2026-12-26.

## Decision

Fission owns a Linux window built from the Lambda surface, lattice and
nested NIL Display provider. Dimension opens the Fission declaration and
projects its default view into two cards. Guest status goes on the left
and lifecycle controls on the right. The checked divider drives both
drawing and hit testing. The public host summary remains headless.

The installed Lambda desktop has a fixed application catalogue. The
nested provider cannot embed a foreign client. Fission therefore runs
its own Ny entry point and offers a separate GTK guest console. There is
no change to an installed desktop or its package policy.

## Trust boundary

A trusted operator selects offline media and launches one local session.
The controller has a private snapshot and a dedicated response pipe. The
child stays in prelaunch until the controller confirms its first frame.
Opening the desk requests start and an initial status read as the operator.
Only the operator can select another image or start another session.

When explicitly enabled, a second inherited pipe carries proposals from a
single local caller. The host assigns this channel an agent identity distinct
from the operator. It accepts only status, pause, resume and shutdown. Each
proposal names the selected guest, current generation, effect and actor on
the display. The operator can reject it or approve it once within 30 seconds.
No grant is issued while the question is on screen. A disconnected pipe,
an expired review or a changed guest invalidates the request.

The controller echoes the displayed revision with each click. The host
rejects responses to previous frames after the decision changes. It also
ignores immediate repeat clicks on a new confirmation. Only the trusted
host can issue a grant. It supplies the policy independently of the app,
keeps the capability in a private Dimension worker and consumes it once.
The worker checks the exact declaration again at consumption. The host
rechecks the binding, liveness, deadline and observed machine state after
transition planning, immediately before dispatch. A change of execution
state advances the generation. Only an approved status receipt discloses
guest state. Closing the request channel leaves operator control available.

## Limits

The operator's Linux user ID and an inherited pipe distinguish local roles.
Neither proves the identity of a person or model. The launcher, GUI session,
source trees, SDKs and display server are trusted. A process with access to
the operator's display or authority to start the ordinary terminal launcher
is already inside this boundary. Do not delegate those privileges to an
assistant. This prototype has no remote service, persistent grants, durable
audit or model connection. Anomalous still needs authenticated principals,
revocable handles and a trusted permission surface for production use.
