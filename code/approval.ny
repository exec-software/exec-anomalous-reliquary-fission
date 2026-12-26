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

# Only the trusted host writes this stream. One worker owns one pending grant.
# issue   action principal actor session target generation now expires
# consume action principal actor session target generation now attended
# revoke
# The host resolves identity, attendance and monotonic time independently.
struct request
  subject: admission_subject
  rule: admission_rule
  now: i64
  expires: i64
  attended: bool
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
  if line.len() > 512 then return Option.None end if
  let words = split(line, " ")
  if vec_length(words) != 9 then return Option.None end if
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
  let now = number_field(vec_get(words, 7).unwrap())
  let last = number_field(vec_get(words, 8).unwrap())
  if now < 0 or last < 0 or (operation == "consume" and last > 1) then
    return Option.None
  end if
  return Option.Some(request {
    subject: who, rule: policy.unwrap(), now: now,
    expires: if operation == "issue" then last else 0 end if,
    attended: operation == "consume" and last == 1
  })
end fn

# Read again at dispatch so even a change to the package edition invalidates approval.
fn declaration(path: text) -> text
  let bytes = read_regular_bytes(path, 65536)
  if bytes.is_error() then return "" end if
  return from_bytes(bytes.unwrap())
end fn

fn spend(path: text, line: text, grant: admission) -> text
  let candidate = parse_request(line, "consume")
  if not candidate.is_some() then
    let live = revoke_admission(grant)
    if line == "revoke" and live then return "revoked" end if
    return "denied"
  end if
  let intent = candidate.unwrap()
  let verdict = consume_admission(grant, declaration(path), intent.subject,
                                  intent.rule.module_id, intent.rule.verb_id,
                                  new_object().unwrap(), intent.now, intent.attended)
  if is_allowed(verdict) then return "allowed" end if
  return "denied"
end fn

fn request_grant(path: text, line: text) -> Option<admission_result>
  let candidate = parse_request(line, "issue")
  if not candidate.is_some() then return Option.None end if
  let ask = candidate.unwrap()
  let issued = issue_admission(declaration(path), ask.subject, ask.rule,
                               new_object().unwrap(), ask.now, ask.expires)
  if not is_allowed(issued.verdict) then return Option.None end if
  return Option.Some(issued)
end fn

fn main() -> i32
  if arg_count() != 1 then return 2 end if
  let path = arg(0)
  let mut pending: Option<admission_result> = Option.None
  while true
    let input = read_line_option()
    if not input.is_some() then
      if pending.is_some() then revoke_admission(pending.unwrap().grant) end if
      return 0
    end if
    let line = input.unwrap()
    let mut reply = "denied"
    if pending.is_some() then
      # Every attempt closes the old grant, including a malformed or duplicate request.
      reply = spend(path, line, pending.unwrap().grant)
      pending = Option.None
    else
      pending = request_grant(path, line)
      if pending.is_some() then reply = "issued" end if
    end if
    writeln(reply)
    flush()
  end while
  return 0
end fn
