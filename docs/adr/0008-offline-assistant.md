# 0008 · Let a local model propose one guest action

Accepted for the hosted development build on 2026-12-26.

## Decision

An operator can launch the Lambda window with `--assistant MODEL.gguf`.
The model and the external request pipe are mutually exclusive. The
ordinary desk launches without either. The assistant is a single-action
classifier. It has no terminal, guest access, tools or conversation history.

NIL Display v1 reports Latin keycodes. The Ny window accepts a short line,
keeps editing separate from control shortcuts and sends the text on Enter
or an Ask click. The line is limited to 96 ASCII characters. Escape cancels
editing, inference or the current proposal. An input revision identifies
which controls were painted when the operator acted. Enter cannot approve.

## Inference

The Linux host pins an offline model descriptor. Each submission starts a
CPU-only `llama-completion` child through Bubblewrap. Its private mount
namespace receives the program, selected libraries, read-only weights and
a read-only prompt built from fixed examples and the typed line. It receives
no guest descriptor, host home, display, network connection or inherited
credentials. The launcher requires a trusted runtime and model. If isolation
is unavailable, the host does not run an unrestricted fallback.

Inference runs separately from the control loop. A timeout, cancellation,
unknown output, incomplete label, extra text or failed child gives no
proposal. Accepted labels are status, pause, resume, shutdown and reject.
The host declines common negations and compound requests before inference.
It requires explicit disposal wording before offering shutdown. These
checks improve suggestions but cannot determine intent reliably.

## Approval and state

A suggestion is displayed only while the same assistant, guest, provider
incarnation and observed state are current. A person reviews an independently
defined effect and guest ID. The window gives them 30 seconds to approve or
decline. The model cannot confirm its own answer. For a local status request
the person sees the result in the desk. The model receives no response.

Each decision has a private Dimension admission session. The host assigns
distinct caller roles, a random private identifier for each QEMU child and
a fresh unrelated receipt tag. The worker checks the exact declaration,
caller, action, provider incarnation, numeric generation, time and attendance.
It verifies the immediate decision receipt, revokes the session and checks
that the receipt is invalidated. The host requires the exact tag and sequence
and checks the live binding again after transition planning. Only QEMU can
confirm the outcome. The receipt is neither durable nor a second way to
authorize a request.

This extends [the hosted control boundary](0007-guest-controls-and-approval.md).
Linux roles do not authenticate an Anomalous account or a particular model.
The installed desktop still requires a host-approved Fission registration.
