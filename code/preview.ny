# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_preview
import nil.std.core
import nil.std.io
import nil.std.nildata
import anomalous.application
import fission

fn fail(reason: text) -> i32
  write_error("Fission preview: " + reason + "\n")
  return 1
end fn

# The preview supplies its own context and instance. Neither identifies a caller
# or grants access to a guest. An empty capability means the public build summary.
fn check_plan(app: Value, owner: text, verb: text, capability: text, result_type: text) -> bool
  let request = plan_invocation(app, owner, verb, "preview", "local")
  if request.is_error() then return false end if
  let plan = request.unwrap()
  if plan.package_id != "org.anomalous.fission" or plan.module_id != owner or
     plan.verb_id != verb or plan.context_id != "preview" or plan.instance_id != "local" or
     plan.gives != result_type or plan.needs_port then return false end if
  if capability == "" then
    if plan.requires.len() != 0 then return false end if
  else
    if plan.requires.len() != 1 or plan.requires[0] != capability then return false end if
  end if

  # Only the host selects a guest. No verb accepts a caller-supplied target.
  let args = new_object().unwrap()
  if not matches_arguments(app, owner, verb, args) then return false end if
  let extra = object_set(args, "guest", string_value("other").unwrap()).unwrap()
  return not matches_arguments(app, owner, verb, extra)
end fn

fn main() -> i32
  let source = read_text("code/fission.nildata")
  if source.is_error() then return fail(source.unwrap_error()) end if
  let opened = open_application(source.unwrap())
  if opened.is_error() then return fail(opened.unwrap_error()) end if
  let app = opened.unwrap()
  let host = "org.anomalous.fission.host"
  let status = "org.anomalous.fission.status"
  let controls = "org.anomalous.fission.lifecycle"
  let navigation = "org.anomalous.fission.navigation"

  let found = discover_modules(app, "")
  let summaries = discover_modules(app, "status")
  let actions = discover_modules(app, "pause")
  if found.len() != 4 or found[0] != host or found[1] != status or found[2] != controls or found[3] != navigation or
     summaries.len() != 2 or summaries[0] != host or summaries[1] != status or
     actions.len() != 1 or actions[0] != controls then
    return fail("Unexpected module discovery results.")
  end if

  if not check_plan(app, host, "status", "", "string") then
    return fail("Unexpected contract for Fission host status.")
  end if
  if not check_plan(app, status, "status", "fission.vm.status.read", "string") then
    return fail("Unexpected contract for guest status.")
  end if
  for verb in ["start", "pause", "resume", "shutdown"]
    if not check_plan(app, controls, verb, "fission.vm." + verb, "") then
      return fail("Unexpected guest lifecycle plan for " + verb + ".")
    end if
    if not plan_invocation(app, host, verb, "preview", "local").is_error() or
       not plan_invocation(app, status, verb, "preview", "local").is_error() then
      return fail("A read-only module accepted " + verb + ".")
    end if
  end for
  for key in ["up", "down", "left", "right", "esc", "enter"]
    if not check_plan(app, navigation, "key-" + key, "fission.vm.key." + key, "") or
       not plan_invocation(app, controls, "key-" + key, "preview", "local").is_error() then
      return fail("Unexpected guest navigation plan for " + key + ".")
    end if
  end for
  if not plan_invocation(app, controls, "monitor", "preview", "local").is_error() then
    return fail("The lifecycle module accepted a monitor command.")
  end if

  # Only the public build summary is bound to code. Guest plans stay data.
  writeln(host_status())
  writeln("Verified eleven guest plans. No guest operation was executed.")
  return 0
end fn
