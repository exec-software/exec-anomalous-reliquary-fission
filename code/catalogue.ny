# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_catalogue

import nil.std.core
import nil.std.io
import nil.std.system
import nil.std.text
import anomalous.inventory
import anomalous.desk
import anomalous.reactor
import anomalous.bridges.lambda
import anomalous.bridges.placement
import lambda.lattice.document
import lambda.lattice.operation
import fission_layout

const identity: text = "org.anomalous.fission"
const version: text = "v1-rc.1"

# Only the private host supplies a measured build and a review decision.
# The declaration supplies no executable, installation path or VM access.
fn declaration(path: text) -> text
  let read = read_regular_bytes(path, 65536)
  if read.is_error() then return "" end if
  let data = read.unwrap()
  for value in data
    if (value as i32) == 0 then return "" end if
  end for
  return from_bytes(data)
end fn

fn summary(snapshot: inventory_snapshot, split: i32) -> text
  let mut digest = "-"
  if snapshot.entries.len() == 1 then digest = snapshot.entries[0].artifact_sha256 end if
  return "ok " + Convert.i64_to_text(snapshot.revision) + " " + snapshot.digest +
         " " + digest + " " + Convert.i64_to_text(split as i64)
end fn

# The menu must always offer exactly the two cards and their two group
# commands. A search only filters the detached rows shown to the caller.
fn expected_commands(menu: reactor_palette) -> bool
  let expected = ["create." + identity, "preset." + identity,
                  "place." + identity + ".status", "place." + identity + ".lifecycle"]
  let rows = palette_commands(menu, "")
  if rows.len() != expected.len() then return false end if
  let mut index: i64 = 0
  for row in rows
    if not row.enabled or row.id != expected[index] then return false end if
    index = index + 1
  end for
  return true
end fn

fn destination(revision: i64) -> Result<reactor_target, text>
  let tab = desk_tab { id: "workbench", title: "Workspace", package_id: "", application: "",
                       view_id: "", personal: true, action_id: "", action_title: "" }
  let strip = add_desk(empty_strip(), tab)
  if strip.is_error() then return Result.Error("Could not prepare the local desk.") end if
  let desk = inspect_desk(strip.unwrap(), revision, 0, [], [], [])
  if desk.is_error() then return Result.Error("Could not inspect the local desk.") end if
  return Result.Ok(reactor_target {
    desk: desk.unwrap(), cell_id: "root", free_cards: 2, free_profiles: 1, unavailable: []
  })
end fn

# A valid default view can still publish extra commands, for example
# through a second view. Reject such a proposal before replacing the menu.
fn candidate_matches(edition: inventory_edition) -> bool
  let target = destination(0)
  if target.is_error() then return false end if
  let pack = reactor_package {
    package_id: edition.package_id, package_version: edition.package_version,
    generation: "preview", declaration: edition.declaration
  }
  let temporary = open_catalogue()
  let registered = register_application(temporary, pack)
  let valid = registered.is_ok() and expected_commands(open_palette(temporary, target.unwrap()))
  return close_catalogue(temporary) and valid
end fn

# Build a new, empty two-slot Lambda tile. A placement consumes its menu.
# Nothing here registers a surface in a running desktop or contacts a guest.
fn overview(host: host_inventory, snapshot: inventory_snapshot,
            edition: inventory_edition, query: text) -> Result<text, text>
  if not restore_inventory(host, [edition]).unwrap_or(false) then
    return Result.Error("Installed build has changed. Review the installation again.")
  end if
  let (blank, names) = new_page("Fission", "root")
  let (tile, strings) = apply(blank, Operation.ConvertCell(ConvertRequest {
    cell: "root", to_kind: kind_tile, arrangement: arrange_columns
  }), names)
  if not tile.ok then return Result.Error("Could not create a Lambda tile.") end if
  let layout = lambda_layout { page: tile.page, names: strings }
  let prepared = destination(tile.page.revision as i64)
  if prepared.is_error() then return Result.Error(prepared.unwrap_error()) end if
  let target = prepared.unwrap()
  let menu = inventory_palette(host, target)
  if not expected_commands(menu) then return Result.Error("Unexpected Fission commands.") end if
  let mut rows = ""
  for row in palette_commands(menu, query)
    if not row.enabled then return Result.Error("Unusable Fission command.") end if
    rows = rows + "\n" + row.id
  end for
  let current = inventory_package(host, edition)
  if current.is_error() then return Result.Error("Fission is no longer installed.") end if
  let placed = place_lambda(menu, "preset." + identity, current.unwrap(), target, layout, "guest")
  if placed.is_error() then return Result.Error("Could not place the Fission overview.") end if
  let split = placed_divider(placed.unwrap())
  if split <= 0 then return Result.Error("Unexpected Lambda card layout.") end if
  return Result.Ok(summary(snapshot, split) + rows)
end fn

fn transact(host: host_inventory, action: text, path: text, artifact: text,
            approved: text, query: text) -> Result<text, text>
  let inspected = inspect_inventory(host)
  if inspected.is_error() then return Result.Error("Cannot inspect the installation.") end if
  let current = inspected.unwrap()
  if current.entries.len() > 1 then return Result.Error("Unexpected inventory scope.") end if
  let installed = current.entries.len() == 1
  if installed then
    let row = current.entries[0]
    if row.package_id != identity or row.store_id != "local" or row.object_id != "fission" then
      return Result.Error("Unexpected inventory entry.")
    end if
  end if
  if action == "init" or (action == "list" and not installed) then
    return Result.Ok(summary(current, 0))
  end if
  if action != "list" and current.revision == 9223372036854775807 then
    return Result.Error("The inventory revision is exhausted.")
  end if
  let editions: array<inventory_edition> = []
  if action == "plan-withdraw" or action == "withdraw" then
    if not installed then return Result.Error("Fission is not installed.") end if
  else
    let source = declaration(path)
    if source == "" or not valid_desk(source) then return Result.Error("Invalid Fission overview.") end if
    let generation = if action == "list" then current.entries[0].object_version else current.revision + 1 end if
    let edition = inventory_edition {
      package_id: identity, package_version: version, store_id: "local", object_id: "fission",
      object_version: generation, artifact_sha256: artifact, declaration: source
    }
    if action == "list" then return overview(host, current, edition, query) end if
    if not candidate_matches(edition) then return Result.Error("Unexpected Fission commands.") end if
    editions.push(edition)
  end if
  if action == "plan" or action == "plan-withdraw" then
    let planned = plan_inventory(host, current.revision, editions)
    if planned.is_error() then return Result.Error("Cannot prepare the catalogue change.") end if
    return Result.Ok(summary(planned.unwrap(), 0))
  end if
  let changed = activate_inventory(host, current.revision, approved, editions)
  if changed.is_error() then
    if changed.unwrap_error() == "uncertain" then
      return Result.Error("Publication uncertain. Reopen and inspect the inventory.")
    end if
    return Result.Error("Catalogue change refused. Review the current build and inventory.")
  end if
  let result = inspect_inventory(host)
  if result.is_error() or result.unwrap().revision != changed.unwrap() or result.unwrap().digest != approved then
    return Result.Error("Could not confirm publication. Reopen the inventory.")
  end if
  return Result.Ok(summary(result.unwrap(), 0))
end fn

fn refused(message: text) -> i32
  write_error(message + "\n")
  return 1
end fn

fn main() -> i32
  if arg_count() != 6 then return refused("Invalid catalogue arguments.") end if
  let action = arg(0)
  let change = action == "apply" or action == "withdraw"
  if not change and action != "init" and action != "list" and action != "plan" and action != "plan-withdraw" then
    return refused("Unknown catalogue operation.")
  end if
  if (change and arg(4).len() != 64) or (not change and arg(4) != "-") or
     (action != "list" and arg(5) != "") then return refused("Invalid catalogue request.") end if
  let opened = open_inventory(arg(1), "local.fission", action == "init")
  if opened.status != "ok" then return refused("Cannot open the Fission inventory.") end if
  let reply = transact(opened.host, action, arg(2), arg(3), arg(4), arg(5))
  if not close_inventory(opened.host).unwrap_or(false) then return refused("Cannot close the inventory.") end if
  if reply.is_error() then return refused(reply.unwrap_error()) end if
  writeln(reply.unwrap())
  return 0
end fn
