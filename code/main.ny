# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_cli
import nil.std.core
import nil.std.io
import nil.std.nildata
import nil.std.system
import fission

fn refused(message: text) -> i32
  write_error(message + "\n")
  return 2
end fn

fn main() -> i32
  if arg_count() == 0 then
    writeln(host_status())
    return 0
  end if
  let mut reply = new_object().unwrap()
  if arg(0) == "plan" and arg_count() == 6 then
    if arg(5) != "available" and arg(5) != "unavailable" then
      return refused("Expected a host KVM observation.")
    end if
    let requested = plan_launch(arg(1), arg(2), arg(3), arg(4), arg(5) == "available")
    if requested.is_error() then return refused(requested.unwrap_error()) end if
    let plan = requested.unwrap()
    reply = object_set(reply, "profile", string_value(plan.profile).unwrap()).unwrap()
    reply = object_set(reply, "memory_mib", integer_value(Convert.i64_to_text(plan.memory_mib)).unwrap()).unwrap()
    reply = object_set(reply, "cpus", integer_value(Convert.i64_to_text(plan.cpus)).unwrap()).unwrap()
    reply = object_set(reply, "accelerator", string_value(plan.accelerator).unwrap()).unwrap()
  else if arg(0) == "firmware" and arg_count() == 4 then
    if arg(3) != "available" and arg(3) != "unavailable" then
      return refused("Expected a host OVMF observation.")
    end if
    let selected = boot_firmware(arg(1), arg(2), arg(3) == "available")
    if selected.is_error() then return refused(selected.unwrap_error()) end if
    reply = object_set(reply, "firmware", string_value(selected.unwrap()).unwrap()).unwrap()
  else if arg(0) == "storage" and (arg_count() == 4 or arg_count() == 5) then
    let capacity = saved_capacity(arg(1), arg(2), arg(3))
    if capacity.is_error() then return refused(capacity.unwrap_error()) end if
    if arg_count() == 5 then
      let disk = installation_format(arg(1), arg(4))
      if disk.is_error() then return refused(disk.unwrap_error()) end if
      reply = object_set(reply, "format", string_value(disk.unwrap()).unwrap()).unwrap()
    end if
    let bytes = Convert.i64_to_text(capacity.unwrap())
    reply = object_set(reply, "capacity", integer_value(bytes).unwrap()).unwrap()
  else if arg(0) == "transition" and arg_count() == 3 then
    let target = next_state(arg(1), arg(2))
    if target.is_error() then return refused(target.unwrap_error()) end if
    reply = object_set(reply, "expected", string_value(target.unwrap()).unwrap()).unwrap()
  else
    return refused("Use the fission launcher for a host session.")
  end if
  writeln(to_json(reply).unwrap())
  return 0
end fn
