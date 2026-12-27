# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_preferences

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.system
import nil.std.text
import anomalous.settings

# The Linux host pins a private settings directory for one locked machine.
# Store all three resource choices together under a single version.
fn decimal(raw: text) -> i64
  if raw.len() < 1 or raw.len() > 19 then return -1 end if
  let value = Convert.try_to_i64(raw).unwrap_or(-1)
  if Convert.i64_to_text(value) != raw then return -1 end if
  return value
end fn

fn valid_resources(value: text) -> bool
  if value == "defaults" then return true end if
  if value.len() > 11 then return false end if
  let fields = split(value, ":")
  if vec_length(fields) != 3 then return false end if
  let memory = decimal(vec_get(fields, 0).unwrap())
  let cores = decimal(vec_get(fields, 1).unwrap())
  let engine = vec_get(fields, 2).unwrap()
  return memory >= 64 and memory <= 4096 and cores >= 1 and cores <= 4 and
         (engine == "auto" or engine == "tcg")
end fn

fn valid_record(record: setting_result) -> bool
  return record.status == "ok" and record.version > 0 and record.setting.kind == "text" and
         valid_resources(record.setting.content)
end fn

fn transact(session: settings_session, action: text, expected: i64, value: text) -> text
  let mut record = read_setting(session, "resources")
  if action == "create" then
    if record.status != "missing" then return "" end if
  else
    if not valid_record(record) then return "" end if
    if action == "write" and record.version != expected then return "" end if
  end if
  if action != "read" then
    record = write_setting(session, "resources", text_setting(value), expected)
    if not valid_record(record) then return "" end if
  end if
  return "ok " + Convert.i64_to_text(record.version) + " " + record.setting.content
end fn

fn refused() -> i32
  write_error("Machine settings unavailable.\n")
  return 1
end fn

fn main() -> i32
  if arg_count() < 2 then return refused() end if
  let action = arg(1)
  let mut version: i64 = 0
  let mut value = ""
  if action == "read" then
    if arg_count() != 2 then return refused() end if
  else
    if (action != "create" and action != "write") or arg_count() != 4 then return refused() end if
    version = decimal(arg(2))
    value = arg(3)
    if not valid_resources(value) then return refused() end if
    if action == "create" and (version != 0 or value == "defaults") then return refused() end if
    if action == "write" and version <= 0 then return refused() end if
  end if

  let opened = open_persistent_settings(arg(0), action == "create")
  let mut reply = ""
  if opened.status == "ok" then
    let scope = settings_scope {
      package_id: "org.anomalous.fission", module_id: "org.anomalous.fission.host", context_id: "machine"
    }
    let access = if action == "read" then "read" else "read_write" end if
    let session = bind_setting(opened.store, scope, "preference", "resources", access)
    reply = transact(session, action, version, value)
    close_settings(session)
  end if
  let closed = close_settings_store(opened.store)
  if not closed.unwrap_or(false) or reply == "" then return refused() end if
  writeln(reply)
  return 0
end fn
