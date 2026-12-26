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

# Bind only the local status function. A declaration cannot grant VM access.
fn main() -> i32
  let source = read_text("code/fission.nildata")
  if source.is_error() then return fail(source.unwrap_error()) end if
  let opened = open_application(source.unwrap())
  if opened.is_error() then return fail(opened.unwrap_error()) end if
  let app = opened.unwrap()
  let host = "org.anomalous.fission.host"
  let request = plan_invocation(app, host, "status", "preview", "local")
  if request.is_error() then return fail(request.unwrap_error()) end if
  let plan = request.unwrap()
  if plan.package_id != "org.anomalous.fission" or plan.gives != "string" or
     plan.requires.len() != 0 or plan.needs_port or
     not matches_arguments(app, host, "status", new_object().unwrap()) then
    return fail("Unexpected contract for Fission host status.")
  end if
  writeln(host_status())
  return 0
end fn
