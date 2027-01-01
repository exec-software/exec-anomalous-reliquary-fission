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
import anomalous.inventory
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

# A tap is an exact operation. No key names or arguments come from the declaration.
fn navigation_right(action: text) -> text
  if action == "key-up" then return "fission.vm.key.up" end if
  if action == "key-down" then return "fission.vm.key.down" end if
  if action == "key-left" then return "fission.vm.key.left" end if
  if action == "key-right" then return "fission.vm.key.right" end if
  if action == "key-esc" then return "fission.vm.key.esc" end if
  if action == "key-enter" then return "fission.vm.key.enter" end if
  return ""
end fn

# Never derive approved rights from an application's own declaration.
fn host_rule(action: text) -> Option<admission_rule>
  let mut owner = "org.anomalous.fission.lifecycle"
  let mut right = "fission.vm." + action
  let mut result_type = ""
  let mut effect = consequence_execute
  let key_right = navigation_right(action)
  if key_right != "" then
    owner = "org.anomalous.fission.navigation"
    right = key_right
    if action == "key-enter" then effect = consequence_destructive end if
  else if action == "status" then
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
  let mut index: i64 = 0
  while index < line.len()
    let ch = byte_at(line, index)
    if ch < 32 or ch > 126 then return Option.None end if
    index = index + 1
  end while
  let words = split(line, " ")
  if vec_length(words) != 11 then return Option.None end if
  if vec_get(words, 0).unwrap() != operation then return Option.None end if
  let policy = host_rule(vec_get(words, 1).unwrap())
  if not policy.is_some() then return Option.None end if
  let actor = vec_get(words, 3).unwrap()
  if actor != "person" and actor != "agent" then return Option.None end if
  if actor != "agent" and policy.unwrap().module_id == "org.anomalous.fission.navigation" then
    return Option.None
  end if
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
  let data = bytes.unwrap()
  for value in data
    if (value as i32) == 0 then return "" end if
  end for
  return from_bytes(data)
end fn

# Only the host may answer. A second issue or malformed response closes
# the one-use session just like cancellation or a disconnected pipe.
fn response_for(issued: admission_request, tag: text) -> Result<request, text>
  if not is_allowed(issued.verdict) or issued.tag != tag or issued.sequence != 1 then
    return Result.Error("denied")
  end if
  writeln("issued")
  flush()
  let response = read_line_option()
  if not response.is_some() then return Result.Error("") end if
  let message = response.unwrap()
  if message == "revoke" then return Result.Error("revoked") end if
  let next = parse_request(message, "consume")
  if not next.is_some() or next.unwrap().tag != issued.tag then return Result.Error("denied") end if
  return Result.Ok(next.unwrap())
end fn

fn cancelled(reason: text, closed: bool) -> text
  if reason == "revoked" and not closed then return "denied" end if
  return reason
end fn

# An authentic denial is also verifiable. Only the immediate allow result
# for this request can be reported, and only after the session closes.
fn result_for(issued: admission_request, receipt: admission_receipt,
              verified: bool, closed: bool, invalidated: bool) -> text
  if not verified or not receipt.allowed or not closed or not invalidated or
     receipt.tag != issued.tag or receipt.sequence != issued.sequence then
    return "denied"
  end if
  return "allowed " + receipt.tag + " " + Convert.i64_to_text(receipt.sequence)
end fn

fn direct(path: text, ask: request) -> text
  let session = start_admission_session(ask.subject, ask.incarnation, ask.tag)
  let issued = issue_session_admission(session, declaration(path), ask.rule,
                                       new_object().unwrap(), ask.now, ask.expires)
  let response = response_for(issued, ask.tag)
  if response.is_error() then
    return cancelled(response.unwrap_error(), revoke_admission_session(session))
  end if
  let intent = response.unwrap()
  let receipt = consume_session_admission(session, issued, intent.incarnation, declaration(path),
                                          intent.subject, intent.rule.module_id, intent.rule.verb_id,
                                          new_object().unwrap(), intent.now, intent.attended)
  let verified = check_admission_receipt(session, receipt)
  let closed = revoke_admission_session(session)
  return result_for(issued, receipt, verified, closed, not check_admission_receipt(session, receipt))
end fn

# The trusted host supplies the reviewed revision and digests outside the
# request stream. Read the declaration afresh at every inventory boundary.
fn current_edition() -> inventory_edition
  return inventory_edition {
    package_id: "org.anomalous.fission", package_version: "v1-rc.1",
    store_id: "local", object_id: "fission", object_version: number_field(arg(2)),
    artifact_sha256: arg(4), declaration: declaration(arg(0))
  }
end fn

fn registered(host: host_inventory, ask: request) -> text
  let inspected = inspect_inventory(host)
  if inspected.is_error() then return "denied" end if
  let snapshot = inspected.unwrap()
  let edition = current_edition()
  if snapshot.revision != edition.object_version or snapshot.digest != arg(3) or
     snapshot.entries.len() != 1 then return "denied" end if
  # Restore compares every field, including the object version, artifact
  # measurement and declaration digest, before exposing the edition.
  if not restore_inventory(host, [edition]).unwrap_or(false) then return "denied" end if
  let session = start_inventory_session(host, current_edition(), ask.subject, ask.incarnation, ask.tag)
  let issued = issue_inventory_admission(session, current_edition(), ask.rule,
                                         new_object().unwrap(), ask.now, ask.expires)
  let response = response_for(issued, ask.tag)
  if response.is_error() then
    return cancelled(response.unwrap_error(), revoke_inventory_session(session))
  end if
  let intent = response.unwrap()
  let receipt = consume_inventory_admission(session, current_edition(), issued, intent.incarnation,
                                            intent.subject, intent.rule.module_id, intent.rule.verb_id,
                                            new_object().unwrap(), intent.now, intent.attended)
  let verified = check_inventory_receipt(session, current_edition(), receipt)
  let closed = revoke_inventory_session(session)
  return result_for(issued, receipt, verified, closed, not check_inventory_receipt(session, current_edition(), receipt))
end fn

fn serve(line: text) -> text
  let candidate = parse_request(line, "issue")
  if not candidate.is_some() then return "denied" end if
  let ask = candidate.unwrap()
  if arg_count() == 1 then return direct(arg(0), ask) end if
  if ask.subject.actor != actor_agent or ask.rule.verb_id == "start" then return "denied" end if
  let opened = open_inventory(arg(1), "local.fission", false)
  if opened.status != "ok" then return "denied" end if
  let reply = registered(opened.host, ask)
  if not close_inventory(opened.host).unwrap_or(false) then return "denied" end if
  return reply
end fn

fn main() -> i32
  if arg_count() != 1 and arg_count() != 5 then return 2 end if
  let input = read_line_option()
  if not input.is_some() then return 0 end if
  let reply = serve(input.unwrap())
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
