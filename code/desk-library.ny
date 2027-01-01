# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_library_view

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.text
import lambda.surface.scene
import lambda.linux.display
import nildisplay
import fission_widgets
import fission_present

const per_page: i32 = 6
const query_limit: i32 = 32

# Keep the parsed display fields and fold each label only once per scan.
struct library_item
  fields: vec<text>
  folded: text
end struct

# Only display data crosses this boundary. A selection is a visible slot
# in one bounded list. The host resolves it against its own observations.
struct shelf
  folder: text
  free: text
  category: text
  page: i32
  dark: bool
  query: text
  editing: bool
  rows: vec<library_item>
  visible: vec<library_item>
end struct

fn category_name(name: text) -> bool
  return name == "machine" or name == "snapshot" or name == "archive" or name == "iso"
end fn

fn valid_item(fields: vec<text>) -> bool
  if vec_length(fields) != 5 or not category_name(vec_get(fields, 0).unwrap()) then return false end if
  let name = vec_get(fields, 1).unwrap()
  let kind = vec_get(fields, 2).unwrap()
  let size = vec_get(fields, 3).unwrap()
  let state = vec_get(fields, 4).unwrap()
  if name.len() < 1 or name.len() > 42 then return false end if
  if state == "ready" then
    if size.len() < 3 or size.len() > 16 then return false end if
    if vec_get(fields, 0).unwrap() == "iso" then
      return kind == "bios" or kind == "uefi" or kind == "both"
    end if
    return kind == "raw" or kind == "qcow2"
  end if
  return (state == "busy" or state == "unavailable") and kind == "-" and size == "-"
end fn

fn add_item(rows: vec<library_item>, line: text) -> bool
  let fields = split(line, "|")
  if vec_length(rows) >= 256 or not valid_item(fields) then return false end if
  let item = library_item { fields: fields, folded: to_lower(vec_get(fields, 1).unwrap()) }
  let _ = vec_push(rows, item)
  return true
end fn

fn last_page(v: shelf) -> i32
  let total = vec_length(v.visible)
  return if total == 0 then 1 else (total + per_page - 1) / per_page end if
end fn

fn select_filter(v: shelf, name: text)
  v.category = name
  let category = if name == "attach" then "iso" else name end if
  v.page = 1
  v.visible = vec_new<library_item>()
  let query = to_lower(v.query)
  let mut index: i32 = 0
  while index < vec_length(v.rows)
    let item = vec_get(v.rows, index).unwrap()
    if (category == "all" or vec_get(item.fields, 0).unwrap() == category) and
       (query == "" or contains(item.folded, query)) then
      let _ = vec_push(v.visible, item)
    end if
    index = index + 1
  end while
end fn

fn number(n: i32) -> text
  return Convert.i64_to_text(n as i64)
end fn

fn select_slot(v: shelf, slot: i32) -> text
  let index = (v.page - 1) * per_page + slot
  if slot < 0 or slot >= per_page or index >= vec_length(v.visible) then return "" end if
  let row = vec_get(v.visible, index).unwrap().fields
  if vec_get(row, 4).unwrap() != "ready" then return "" end if
  return "review " + number(slot + 1)
end fn

fn shortcut(v: shelf, key: text) -> text
  return if v.editing then "" else key end if
end fn

fn tab(c: canvas, left: i32, width: i32, name: text, title: text, key: text, v: shelf)
  let current = v.category == name
  let ink = if current or c.hover == name then role_display else role_ink end if
  label(c, left + 8, 233, title, text_label, ink)
  label(c, left + width - 21, 237, shortcut(v, key), text_ambient, ink)
  if current or c.hover == name then
    let mark = if current then role_accent else role_ink end if
    c.page = fill(c.page, depth_surface, mark, left, 278, width, 4)
  end if
end fn

fn item_icon(c: canvas, kind: text, y: i32, ink: i32)
  let x = 87
  if kind == "machine" then
    stroke(c, x, y - 10, x + 16, y - 10, ink)
    stroke(c, x, y - 10, x, y + 6, ink)
    stroke(c, x + 16, y - 10, x + 16, y + 6, ink)
    stroke(c, x, y + 6, x + 16, y + 6, ink)
    stroke(c, x + 8, y + 6, x + 8, y + 12, ink)
    stroke(c, x + 3, y + 12, x + 13, y + 12, ink)
  else if kind == "snapshot" then
    c.page = ring(c.page, depth_surface, ink, x + 8, y, 9, false)
    stroke(c, x + 8, y - 8, x + 8, y, ink)
    stroke(c, x + 8, y, x + 12, y + 4, ink)
  else if kind == "iso" then
    c.page = ring(c.page, depth_surface, ink, x + 8, y, 10, false)
    c.page = ring(c.page, depth_surface, ink, x + 8, y, 3, false)
    stroke(c, x + 11, y - 5, x + 13, y - 9, ink)
    stroke(c, x + 5, y + 5, x + 3, y + 9, ink)
  else
    stroke(c, x + 8, y - 12, x + 8, y + 5, ink)
    stroke(c, x + 2, y - 4, x + 8, y + 5, ink)
    stroke(c, x + 14, y - 4, x + 8, y + 5, ink)
    stroke(c, x, y + 11, x + 16, y + 11, ink)
  end if
end fn

fn format_label(kind: text) -> text
  if kind == "raw" then return "Raw" end if
  if kind == "qcow2" then return "QCOW2" end if
  if kind == "bios" then return "BIOS" end if
  if kind == "uefi" then return "UEFI" end if
  if kind == "both" then return "BIOS + UEFI" end if
  return "-"
end fn

fn draw_item(c: canvas, top: i32, row: i32, fields: vec<text>, v: shelf)
  let category = vec_get(fields, 0).unwrap()
  let state = vec_get(fields, 4).unwrap()
  let active = state == "ready" and c.hover == "review " + number(row + 1)
  let ink = if state == "ready" then role_display else role_ink end if
  let mark = if state == "ready" then role_accent else role_ink_dim end if
  let y = top + 20
  if active then c.page = fill(c.page, depth_surface, role_accent, 43, top + 9, 3, 50) end if
  stroke(c, 43, top, 957, top, role_line)
  if state == "ready" and not v.editing then label(c, 58, y + 3, number(row + 1), text_ambient, role_ink) end if
  item_icon(c, category, top + 34, mark)
  # Keep the host's disambiguating suffix visible even on a long disc name.
  let name = vec_get(fields, 1).unwrap()
  if name.len() > 34 then
    label(c, 120, y + 3, name, text_ambient, ink)
  else
    label(c, 120, y, name, text_label, ink)
  end if
  label(c, 512, y, if category == "iso" then "ISO" else capitalize(category) end if, text_label, role_ink)
  label(c, 642, y, format_label(vec_get(fields, 2).unwrap()), text_label, role_ink)
  label(c, 736, y, vec_get(fields, 3).unwrap(), text_label, role_ink)
  if state == "ready" then
    let action = if v.category == "attach" then "Attach"
                 else if category == "machine" or category == "iso" then "Setup" else "Review" end if
    label(c, 870, y, action, text_label, if active then role_accent else role_display end if)
    stroke(c, 942, y + 5, 947, y + 13, mark)
    stroke(c, 947, y + 13, 942, y + 21, mark)
  else
    label(c, 870, y, if state == "busy" then "In use" else "Unavailable" end if, text_label, role_ink)
  end if
end fn

fn draw_search(c: canvas, v: shelf)
  let ink = if v.editing then role_accent else role_ink end if
  let edge = if c.hover == "search" or v.editing then role_display else role_line end if
  stroke(c, 397, 127, 745, 127, edge)
  stroke(c, 397, 127, 397, 203, edge)
  stroke(c, 745, 127, 745, 203, edge)
  stroke(c, 397, 203, 745, 203, edge)
  if v.editing then c.page = fill(c.page, depth_surface, role_accent, 397, 200, 348, 4) end if
  c.page = ring(c.page, depth_surface, ink, 420, 161, 9, false)
  stroke(c, 426, 168, 433, 180, ink)
  if v.query == "" then
    label(c, 447, 152, if v.editing then "Type a name" else "Find by name" end if, text_label, role_ink)
    if not v.editing then label(c, 720, 155, "F", text_ambient, role_ink) end if
  else
    if v.query.len() > 21 then
      label(c, 447, 155, v.query, text_ambient, role_display)
    else
      label(c, 447, 152, v.query, text_label, role_display)
    end if
    let clear_ink = if c.hover == "clear" then role_accent else role_ink end if
    stroke(c, 716, 156, 728, 175, clear_ink)
    stroke(c, 716, 175, 728, 156, clear_ink)
  end if
end fn

fn draw_library(output: i64, v: shelf, hover: text) -> text
  let c = desk_chrome(0, v.dark, hover, not v.editing)
  let attaching = v.category == "attach"
  label(c, 43, 116, if attaching then "Attach an ISO" else "Machine library" end if, text_reading, role_display)
  if v.folder.len() > 30 then
    label(c, 43, 176, v.folder, text_ambient, role_ink)
  else
    label(c, 43, 172, v.folder, text_label, role_ink)
  end if
  draw_search(c, v)
  button(c, 765, 127, "choose", if attaching then "Other ISO" else "Open image" end if, shortcut(v, "O"), true)
  stroke(c, 43, 280, 957, 280, role_line)
  if attaching then
    item_icon(c, "iso", 246, role_accent)
    label(c, 120, 233, "The disc is read-only. Starting an installer can overwrite the saved disk.", text_label, role_display)
  else
    tab(c, 43, 77, "all", "All", "0", v)
    tab(c, 138, 118, "machine", "Machines", "M", v)
    tab(c, 274, 120, "snapshot", "Snapshots", "B", v)
    tab(c, 412, 114, "archive", "Archives", "E", v)
    tab(c, 544, 94, "iso", "ISOs", "I", v)
    label(c, 813, 233, v.free + " free", text_label, role_ink)
  end if
  label(c, 120, 301, "NAME", text_ambient, role_ink)
  label(c, 512, 301, "TYPE", text_ambient, role_ink)
  label(c, 642, 301, if attaching then "FIRMWARE" else "FORMAT" end if, text_ambient, role_ink)
  label(c, 736, 301, if attaching then "SIZE" else "CAPACITY" end if, text_ambient, role_ink)
  let total = vec_length(v.visible)
  let offset = (v.page - 1) * per_page
  let mut row: i32 = 0
  while row < per_page and row + offset < total
    draw_item(c, 338 + row * 70, row, vec_get(v.visible, row + offset).unwrap().fields, v)
    row = row + 1
  end while
  if total == 0 then
    stroke(c, 43, 338, 957, 338, role_line)
    c.page = corner_marks(c.page, depth_surface, role_line, 55, 394, 137, 205, 12)
    stroke(c, 82, 470, 110, 470, role_accent)
    stroke(c, 110, 470, 122, 487, role_accent)
    stroke(c, 122, 487, 165, 487, role_accent)
    stroke(c, 165, 487, 165, 549, role_accent)
    stroke(c, 165, 549, 82, 549, role_accent)
    stroke(c, 82, 549, 82, 470, role_accent)
    let empty = vec_length(v.rows) == 0
    let title = if attaching and empty then "No ISOs in this folder" else if attaching then "No matching ISOs"
                else if empty then "No library items yet" else "No matching items" end if
    label(c, 232, 434, title, text_reading, role_display)
    label(c, 232, 516, if attaching and empty then "Choose Other ISO to browse elsewhere, or add a disc and refresh."
          else if attaching then "Edit or clear the search, or choose Other ISO."
          else if empty then "Add an ISO to this folder or open an image to save a machine."
          else if v.query != "" then "Edit or clear the search, or choose another type."
          else "Choose All to see the rest of this folder." end if, text_label, role_ink)
  end if
  let pages = last_page(v)
  let back = if v.page > 1 then "previous" else "" end if
  let ahead = if v.page < pages then "next" else "" end if
  sized_button(c, 43, 792, 140, back, "Previous", shortcut(v, "P"), false)
  sized_button(c, 200, 792, 140, ahead, "Next", shortcut(v, "N"), false)
  label(c, 373, 815, "Page " + number(v.page) + " of " + number(pages), text_label, role_ink)
  sized_button(c, 627, 792, 155, "refresh", "Refresh", shortcut(v, "R"), false)
  let searching = v.editing or v.query != ""
  sized_button(c, 802, 792, 155, "close", if attaching then "Back" else "Close" end if,
               if searching then "" else "ESC" end if, false)
  let suffix = if total == 1 then " item" else " items" end if
  let count = if attaching then number(total) + " of " + number(vec_length(v.rows)) +
              if vec_length(v.rows) == 1 then " ISO" else " ISOs" end if
              else if v.category == "all" and v.query == "" then number(total) + suffix + " in folder"
              else number(total) + " of " + number(vec_length(v.rows)) + " items" end if
  label(c, 43, 945, count, text_label, role_ink)
  let tip = if v.editing and v.query.len() == query_limit then "32 character limit. Backspace to edit."
            else if v.editing then "Enter to use shortcuts. Esc to clear the search."
            else if v.query != "" then "F to edit the search. Esc to clear it."
            else if attaching and total > 0 then "Choose a disc to return to setup before boot."
            else if attaching then "Back returns to setup without a disc."
            else if total > 0 then "Choose a row or press 1-6 to review before boot."
            else "Refresh after adding a machine, ISO or backup." end if
  label(c, 576, 945, tip, text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn library_target(v: shelf, x: i32, y: i32) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  if x < 43 or x > 957 then return "" end if
  if x >= 397 and x <= 745 and y >= 127 and y <= 203 then
    if x >= 700 and v.query != "" then return "clear" end if
    return "search"
  end if
  if x >= 765 and y >= 127 and y <= 203 then return "choose" end if
  if v.category != "attach" and y >= 215 and y <= 282 then
    if x <= 120 then return "all" end if
    if x >= 138 and x <= 256 then return "machine" end if
    if x >= 274 and x <= 394 then return "snapshot" end if
    if x >= 412 and x <= 526 then return "archive" end if
    if x >= 544 and x <= 638 then return "iso" end if
  end if
  if y >= 338 and y < 758 then return select_slot(v, (y - 338) / 70) end if
  if y >= 792 and y <= 868 then
    if x <= 183 and v.page > 1 then return "previous" end if
    if x >= 200 and x <= 340 and v.page < last_page(v) then return "next" end if
    if x >= 627 and x <= 782 then return "refresh" end if
    if x >= 802 then return "close" end if
  end if
  return ""
end fn

fn library_key(v: shelf, key: i64) -> text
  if key == 27 and v.query != "" then return "clear" end if
  if v.editing then
    if key == 13 or key == 27 then return "finish" end if
    if key == 8 and v.query != "" then return "erase" end if
    return ""
  end if
  if key == 102 or key == 47 then return "search" end if
  if key == 27 then return "close" end if
  if key == 116 then return "theme" end if
  if key == 114 then return "refresh" end if
  if key == 111 then return "choose" end if
  if key == 110 and v.page < last_page(v) then return "next" end if
  if key == 112 and v.page > 1 then return "previous" end if
  if key >= 49 and key <= 54 then return select_slot(v, (key - 49) as i32) end if
  if v.category == "attach" then return "" end if
  if key == 48 then return "all" end if
  if key == 109 then return "machine" end if
  if key == 98 then return "snapshot" end if
  if key == 101 then return "archive" end if
  if key == 105 then return "iso" end if
  return ""
end fn

fn search_text(handle: i64, query: text) -> text
  let length = dp_event_field(handle, "text_length").unwrap_or(0)
  let mut result = query
  let mut i: i64 = 0
  while i < length and result.len() < query_limit
    let key = dp_event_field(handle, "text_scalar_" + Convert.i64_to_text(i)).unwrap_or(0)
    if key >= 32 and key <= 126 and key != 124 then result = result + from_byte(key) end if
    i = i + 1
  end while
  return result
end fn

pub fn show_library(session: i64, output: i64, edge: i32, path: text, once: bool) -> text
  let read = read_regular_bytes(path, 32768)
  if read.is_error() then return "Cannot read the machine library." end if
  let rows = vec_new<library_item>()
  let mut header = ""
  let mut line = ""
  for ch in read.unwrap()
    let code = ch as i64
    if code == 10 then
      if header == "" then
        if line == "" then return "Empty library header." end if
        header = line
      else
        if not add_item(rows, line) then return "Invalid library item." end if
      end if
      line = ""
    else
      let limit = if header == "" then 128 else 100 end if
      if code < 32 or code > 126 or line.len() >= limit then return "Invalid library record." end if
      line = line + from_byte(code)
    end if
  end for
  if header == "" then
    header = line
  else
    if not add_item(rows, line) then return "Invalid library item." end if
  end if
  let fields = split(header, "|")
  if edge != 500 or vec_length(fields) < 5 or vec_length(fields) > 6 then return "Invalid library header." end if
  let query = vec_get(fields, 5).unwrap_or("")
  if vec_length(fields) == 6 and (query == "" or query.len() > query_limit) then return "Invalid library search." end if
  let category = vec_get(fields, 2).unwrap()
  let page = Convert.try_to_i64(vec_get(fields, 3).unwrap()).unwrap_or(0)
  let theme = vec_get(fields, 4).unwrap()
  let v = shelf {
    folder: vec_get(fields, 0).unwrap(), free: vec_get(fields, 1).unwrap(), category: category,
    page: 1, dark: theme == "1", query: query, editing: false, rows: rows, visible: vec_new<library_item>()
  }
  if (category != "all" and category != "attach" and not category_name(category)) or (theme != "0" and theme != "1") or
     v.folder.len() < 1 or v.folder.len() > 42 or v.free.len() < 3 or v.free.len() > 16 then
    return "Invalid library header."
  end if
  if category == "attach" then
    let mut i: i32 = 0
    while i < vec_length(rows)
      if vec_get(vec_get(rows, i).unwrap().fields, 0).unwrap() != "iso" then return "Invalid attachment item." end if
      i = i + 1
    end while
  end if
  select_filter(v, category)
  if page < 1 or page > (last_page(v) as i64) then return "Invalid library page." end if
  v.page = page as i32
  let commits = dp_output_field(output, "text_commits").unwrap_or(0) == 1
  let mut typing = false
  let mut hover = ""
  let mut pressed = ""
  let mut held: i64 = 0
  let mut dirty = true
  let mut suspended = false
  while true
    if dirty and not suspended then
      let themed = set_theme(output, v.dark)
      if themed != "" then return themed end if
      let issue = draw_library(output, v, hover)
      if issue != "" or once then return issue end if
      dirty = false
    end if
    let event = dp_wait(session, 250)
    if event.is_error() then return event.unwrap_error() end if
    let handle = event.unwrap()
    if handle == 0 then continue end if
    let kind = dp_event_field(handle, "kind").unwrap_or(-1)
    let mut action = ""
    if kind == ND_CLOSE_REQUESTED then
      action = "close"
    else if kind == ND_SESSION_SUSPENDED or kind == ND_SESSION_RESUMED or kind == ND_OUTPUT_CHANGED then
      if kind != ND_OUTPUT_CHANGED then suspended = kind == ND_SESSION_SUSPENDED end if
      pressed = ""
      held = 0
      typing = false
      dirty = true
    else if not suspended then
      if kind == ND_POINTER_MOVED or kind == ND_POINTER_PRESSED or kind == ND_POINTER_RELEASED then
        let x = dp_event_field(handle, "x_thousandths").unwrap_or(-1) as i32
        let y = dp_event_field(handle, "y_thousandths").unwrap_or(-1) as i32
        let target = library_target(v, x, y)
        if target != hover then
          hover = target
          dirty = true
        end if
        if dp_event_field(handle, "button").unwrap_or(0) == ND_BUTTON_LEFT then
          if kind == ND_POINTER_PRESSED then pressed = target end if
          if kind == ND_POINTER_RELEASED then
            if pressed == target then action = target end if
            pressed = ""
          end if
        end if
      else if kind == ND_TEXT_COMMITTED and v.editing and typing then
        let updated = search_text(handle, v.query)
        if updated != v.query then
          v.query = updated
          action = "filter"
        end if
      else if kind == ND_KEY_PRESSED or kind == ND_KEY_RELEASED then
        let key = dp_event_field(handle, "keycode").unwrap_or(0)
        let mods = dp_event_field(handle, "modifiers").unwrap_or(0)
        let repeated = dp_event_field(handle, "key_repeat").unwrap_or(0) == 1
        if kind == ND_KEY_RELEASED then
          if held == key then held = 0 end if
        else if v.editing then
          # The commit from the shortcut that focused the field is not input.
          typing = key != held
          if (not repeated or key == 8) and mods % 4096 == 0 then action = library_key(v, key) end if
          if not commits and typing and mods % 4096 == 0 and key >= 32 and key <= 126 and
             key != 124 and v.query.len() < query_limit then
            v.query = v.query + from_byte(key)
            action = "filter"
          end if
        else if not repeated and held == 0 and mods % 4096 == 0 then
          held = key
          action = library_key(v, key)
        end if
      end if
    end if
    let released = dp_release_event(handle)
    if released.is_error() then return released.unwrap_error() end if
    if action == "" then continue end if
    v.editing = action == "search" or action == "filter" or action == "erase"
    if action == "close" then
      writeln("cancel")
      return ""
    else if action == "search" or action == "finish" then
      typing = false
    else if action == "clear" or action == "erase" or action == "filter" then
      if action == "clear" then v.query = "" end if
      if action == "erase" then v.query = substring(v.query, 0, (v.query.len() - 1) as i64) end if
      select_filter(v, v.category)
    else if action == "theme" then
      v.dark = not v.dark
    else if action == "all" or category_name(action) then
      select_filter(v, action)
    else if action == "previous" then
      v.page = v.page - 1
    else if action == "next" then
      v.page = v.page + 1
    else
      let suffix = if v.query == "" then "" else "|" + v.query end if
      let theme_flag = if v.dark then " 1" else " 0" end if
      writeln(action + " " + v.category + " " + number(v.page) + theme_flag + suffix)
      return ""
    end if
    # A pointer press on the old page cannot select a new row on release.
    pressed = ""
    hover = ""
    dirty = true
  end while
  return ""
end fn
