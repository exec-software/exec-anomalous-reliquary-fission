# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_layout

import nil.std.core
import nil.std.collections
import nil.std.nildata
import anomalous.application
import anomalous.bridges.lambda
import lambda.host.manifest
import lambda.host.catalogue
import lambda.lattice.document
import lambda.lattice.operation
import lambda.surface.layout

# A Fission card has exactly one atom. The order comes from the shipped
# view, so swapping the cards cannot silently swap the meaning of a click.
fn card_matches(view: lambda_layout, card: i32, id: text) -> bool
  if card == none_index then return false end if
  let atom = edge(view.page.card_first_atom, card)
  if atom == none_index or edge(view.page.atom_next, atom) != none_index then return false end if
  return text_of(view.names, value_at(view.page.atom_type, atom)) == id
end fn

# Lambda searches card metadata. Dimension also searches the verbs and
# headless modules, so its results are intentionally broader.
fn catalogue_matches(pack: lambda_package) -> bool
  let status = lambda.host.catalogue::atom_named(pack.catalogue, pack.names, "org.anomalous.fission.status")
  let controls = lambda.host.catalogue::atom_named(pack.catalogue, pack.names, "org.anomalous.fission.lifecycle")
  if status == not_found or controls == not_found then return false end if
  for query in ["", "Fission", "vm"]
    if vec_length(search(pack.catalogue, pack.names, query)) != 2 then return false end if
  end for
  let summaries = search(pack.catalogue, pack.names, "status")
  if vec_length(summaries) != 1 or value_at(summaries, 0) != status then return false end if
  for verb in ["start", "pause", "resume", "shutdown"]
    let hits = search(pack.catalogue, pack.names, verb)
    if vec_length(hits) != 1 or value_at(hits, 0) != controls then return false end if
  end for
  return true
end fn

# Resolve the checked default view once at startup. Painting and hit tests
# both use the resulting edge in the display provider's 0..1000 coordinates.
pub fn divider(source: text) -> i32
  let opened = open_lambda(source)
  if opened.is_error() then return -1 end if
  let pack = opened.unwrap()
  let held = pack.manifest
  if package_count(held) != 1 or module_count(held) != 4 or exposure_count(held) != 2 or
     vec_length(card_exposures(held)) != 2 or not catalogue_matches(pack) or
     text_of(pack.names, value_at(held.package_id, 0)) != "org.anomalous.fission" then
    return -1
  end if
  let host = plan_module(pack.declaration, "org.anomalous.fission.host", "overview", "local")
  if host.is_error() or host.unwrap().surface != "" then return -1 end if
  let navigation = plan_module(pack.declaration, "org.anomalous.fission.navigation", "overview", "local")
  if navigation.is_error() or navigation.unwrap().surface != "" then return -1 end if
  let selected = select_view(pack.declaration, "")
  if selected.is_error() then return -1 end if
  let view_id = object_get(selected.unwrap(), "id").unwrap().unwrap()
  if text_value(view_id).unwrap_or("") != "overview" then return -1 end if

  let result = lambda_view(source, "")
  if result.is_error() then return -1 end if
  return placed_divider(result.unwrap())
end fn

# A fresh Reactor placement must satisfy the same geometry and card order
# as the regular desk before the host can advertise its commands.
pub fn placed_divider(view: lambda_layout) -> i32
  let page = view.page
  if not check(page) or cell_count(page) != 1 or card_count(page) != 2 or
     value_at(page.cell_kind, 0) != kind_tile or value_at(page.cell_arrangement, 0) != arrange_columns then
    return -1
  end if
  let left = edge(page.cell_first_card, 0)
  if not card_matches(view, left, "org.anomalous.fission.status") then return -1 end if
  let right = edge(page.card_next, left)
  if not card_matches(view, right, "org.anomalous.fission.lifecycle") then return -1 end if

  let boxes = lay_out(page, 1000, 1000)
  let split = value_at(boxes.card_x, right)
  if split <= 0 or split >= 1000 or vec_length(boxes.order) != 2 or
     value_at(boxes.card_x, left) != 0 or value_at(boxes.card_width, left) != split or
     value_at(boxes.card_width, right) != 1000 - split or
     value_at(boxes.card_y, left) != 0 or value_at(boxes.card_y, right) != 0 or
     value_at(boxes.card_height, left) != 1000 or value_at(boxes.card_height, right) != 1000 then
    return -1
  end if
  return split
end fn

pub fn valid_desk(source: text) -> bool
  return divider(source) > 0
end fn
