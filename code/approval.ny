# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_approval

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.nildata
import nil.std.system
import nil.std.text
import anomalous.admission
import anomalous.warrant

# Only the trusted host writes this stream. One worker owns one private session and one decision.
# issue   action principal actor session target generation now expires  incarnation tag
# consume action principal actor session target generation now attended incarnation tag
# revoke
# The host resolves identity, attendance and monotonic time independently.
struct request
  subject: admission_subject
  rule: admission_rule
  now: i64
  expires: i64
  attended: bool
  incarnation: text
  tag: text
end struct

# Never derive approved rights from an application's own declaration.
fn host_rule(action: text) -> Option<admission_rule>
  let mut owner = "org.anomalous.fission.lifecycle"
  let mut right = "fission.vm." + action
  let mut result_type = ""
  let mut effect = consequence_execute
  if action == "status" then
    owner = "org.anomalous.fission.status"
    right = "fission.vm.status.read"
    result_type = "string"
    effect = consequence_outward
  else if action == "pause" then
    effect = consequence_interrupt
  else if action == "shutdown" then
    effect = consequence_destructive
  else if action != "start" and action != "resume" then
    return Option.None
  end if
  return Option.Some(admission_rule {
    package_id: "org.anomalous.fission", package_version: "v1-rc.1",
    module_id: owner, verb_id: action, capabilities: [right],
    gives: result_type, consequence: effect
  })
end fn

fn number_field(raw: text) -> i64
  let value = Convert.try_to_i64(raw).unwrap_or(-1)
  if Convert.i64_to_text(value) != raw then return -1 end if
  return value
end fn

fn parse_request(line: text, operation: text) -> Option<request>
  if line.len() > 768 then return Option.None end if
  let words = split(line, " ")
  if vec_length(words) != 11 then return Option.None end if
  if vec_get(words, 0).unwrap() != operation then return Option.None end if
  let policy = host_rule(vec_get(words, 1).unwrap())
  if not policy.is_some() then return Option.None end if
  let actor = vec_get(words, 3).unwrap()
  if actor != "person" and actor != "agent" then return Option.None end if
  let who = admission_subject {
    principal_id: vec_get(words, 2).unwrap(), session_id: vec_get(words, 4).unwrap(),
    actor: if actor == "agent" then actor_agent else actor_person end if,
    context_id: "fission", instance_id: "console",
    target_id: vec_get(words, 5).unwrap(), target_generation: number_field(vec_get(words, 6).unwrap())
  }
  # The kit checks identifier syntax and tag separation. The provider's
  # private incarnation must also be independent of every public identifier.
  let incarnation = vec_get(words, 9).unwrap()
  let tag = vec_get(words, 10).unwrap()
  let revision = Convert.i64_to_text(who.target_generation)
  if incarnation == tag or incarnation == who.principal_id or incarnation == who.session_id or
     incarnation == who.target_id or incarnation == who.context_id or
     incarnation == who.instance_id or incarnation == revision or tag == revision then
    return Option.None
  end if
  let now = number_field(vec_get(words, 7).unwrap())
  let last = number_field(vec_get(words, 8).unwrap())
  if now < 0 or last < 0 or (operation == "consume" and last > 1) then
    return Option.None
  end if
  return Option.Some(request {
    subject: who, rule: policy.unwrap(), now: now,
    expires: if operation == "issue" then last else 0 end if,
    attended: operation == "consume" and last == 1, incarnation: incarnation, tag: tag
  })
end fn

# Read again at dispatch so even a change to the package edition invalidates approval.
fn declaration(path: text) -> text
  let bytes = read_regular_bytes(path, 65536)
  if bytes.is_error() then return "" end if
  return from_bytes(bytes.unwrap())
end fn

# Keep the SDK session and request private, typed and scoped to this decision.
fn serve(path: text, line: text) -> text
  let candidate = parse_request(line, "issue")
  if not candidate.is_some() then return "denied" end if
  let ask = candidate.unwrap()
  let session = start_admission_session(ask.subject, ask.incarnation, ask.tag)
  let issued = issue_session_admission(session, declaration(path), ask.rule,
                                       new_object().unwrap(), ask.now, ask.expires)
  if not is_allowed(issued.verdict) or issued.tag != ask.tag or issued.sequence != 1 then
    revoke_admission_session(session)
    return "denied"
  end if
  writeln("issued")
  flush()
  let response = read_line_option()
  if not response.is_some() then
    revoke_admission_session(session)
    return ""
  end if

  let message = response.unwrap()
  if message == "revoke" then
    if revoke_admission_session(session) then return "revoked" end if
    return "denied"
  end if
  let next = parse_request(message, "consume")
  if not next.is_some() or next.unwrap().tag != issued.tag then
    revoke_admission_session(session)
    return "denied"
  end if
  let intent = next.unwrap()
  let receipt = consume_session_admission(session, issued, intent.incarnation, declaration(path),
                                          intent.subject, intent.rule.module_id, intent.rule.verb_id,
                                          new_object().unwrap(), intent.now, intent.attended)
  # An authentic denial is also verifiable. Only the immediate allow result
  # for this request can be reported, and only after the session closes.
  let verified = check_admission_receipt(session, receipt)
  let closed = revoke_admission_session(session)
  let invalidated = not check_admission_receipt(session, receipt)
  if not verified or not receipt.allowed or not closed or not invalidated or
     receipt.tag != issued.tag or receipt.sequence != issued.sequence then
    return "denied"
  end if
  return "allowed " + receipt.tag + " " + Convert.i64_to_text(receipt.sequence)
end fn

fn main() -> i32
  if arg_count() != 1 then return 2 end if
  let input = read_line_option()
  if not input.is_some() then return 0 end if
  let reply = serve(arg(0), input.unwrap())
  if reply == "" then return 0 end if
  writeln(reply)
  flush()
  # The owner closes stdin after the terminal reply. Never open a second
  # session under a replayed tag, even if another line was already buffered.
  while read_line_option().is_some()
    writeln("denied")
    flush()
  end while
  return 0
end fn
