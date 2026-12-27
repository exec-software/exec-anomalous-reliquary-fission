# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_storage

import nil.std.core
import nil.std.collections
import lambda.surface.scene
import fission_widgets
import fission_present

# The host pins the folder and measures the disks. The desk can only
# propose a new limit. It cannot choose a different destination.
pub struct folder_view
  name: text
  machines: i64
  snapshots: i64
  disks: i64
  copies: i64
  current: i64
  proposed: i64
  free: i64
end struct

fn amount(parts: vec<text>, index: i32) -> i64
  let field = vec_get(parts, index).unwrap()
  let value = Convert.try_to_i64(field).unwrap_or(-1)
  if Convert.i64_to_text(value) != field then return -1 end if
  return value
end fn

pub fn folder_values(parts: vec<text>) -> folder_view
  if vec_length(parts) != 24 then
    return folder_view { name: "", machines: 0, snapshots: 0, disks: 0, copies: 0, current: 0, proposed: 0, free: 0 }
  end if
  let limit = amount(parts, 22)
  return folder_view {
    name: vec_get(parts, 17).unwrap(), machines: amount(parts, 18), snapshots: amount(parts, 19),
    disks: amount(parts, 20), copies: amount(parts, 21), current: limit, proposed: limit, free: amount(parts, 23)
  }
end fn

pub fn valid_folder(v: folder_view) -> bool
  return v.machines >= 0 and v.snapshots >= 0 and v.disks >= 0 and v.copies >= 0 and
         v.disks <= 9223372036854775807 - v.copies and v.current >= 0 and v.current <= 65536 and v.free >= 0
end fn

# Never round remaining capacity up to a disk size we would refuse.
# Keep the two largest nonzero units. A plus denotes a smaller remainder.
fn size_label(bytes: i64) -> text
  if bytes == 0 then return "0 B" end if
  let mut unit: i64 = 1125899906842624
  let mut left = bytes
  let mut label = ""
  for suffix in [" PiB", " TiB", " GiB", " MiB", " KiB", " B"]
    let count = left / unit
    if count > 0 then
      left = left % unit
      let part = Convert.i64_to_text(count) + suffix
      if label != "" then
        return label + " " + part + if left > 0 then "+" else "" end if
      end if
      if left == 0 then return part end if
      label = part
    end if
    unit = unit / 1024
  end for
  return label
end fn

fn limit_label(gib: i64) -> text
  if gib == 0 then return "Off" end if
  return Convert.i64_to_text(gib) + " GiB"
end fn

fn fits(v: folder_view) -> bool
  return v.proposed == 0 or v.proposed * 1073741824 >= v.disks + v.copies
end fn

fn usage_row(c: canvas, y: i32, ink: i32, name: text, count: i64, bytes: i64)
  c.page = fill(c.page, depth_surface, ink, 43, y + 6, 9, 14)
  label(c, 65, y, name + "   /   " + Convert.i64_to_text(count), text_label, role_ink)
  label(c, 297, y, size_label(bytes), text_label, role_display)
end fn

pub fn draw_folder(output: i64, v: folder_view, edge: i32, dark: bool, hover: text) -> text
  let c = desk_frame(edge, dark, hover)
  let total = v.disks + v.copies
  let limit = v.current * 1073741824
  label(c, 43, 154, "FOLDER USAGE", text_ambient, role_ink)
  label(c, 43, 216, v.name, text_label, role_display)
  label(c, 43, 292, size_label(total) + " of virtual disks", text_reading, role_display)

  # Show the split against the current limit. When it is off or already
  # exceeded the full bar represents the actual total.
  let scale = if limit > total then limit else total end if
  let width = edge - 86
  c.page = fill(c.page, depth_surface, role_line, 43, 388, width, 19)
  if scale > 0 then
    let ratio = (width as f64) / (scale as f64)
    let used = if total == scale then width else ((total as f64) * ratio) as i32 end if
    let first = if v.copies == 0 then used else ((v.disks as f64) * ratio) as i32 end if
    if first > 0 then c.page = fill(c.page, depth_surface, role_accent, 43, 388, first, 19) end if
    if used > first then c.page = fill(c.page, depth_surface, role_display, 43 + first, 388, used - first, 19) end if
  end if
  usage_row(c, 453, role_accent, "Machines", v.machines, v.disks)
  usage_row(c, 520, role_display, "Snapshots", v.snapshots, v.copies)
  stroke(c, 43, 590, edge - 43, 590, role_line)
  label(c, 43, 635, "Current limit", text_label, role_ink)
  label(c, 297, 635, limit_label(v.current), text_label, role_display)
  if limit > 0 then
    let over = total > limit
    label(c, 43, 698, if over then "Over limit" else "Remaining capacity" end if, text_label, role_ink)
    label(c, 297, 698, size_label(if over then total - limit else limit - total end if),
          text_label, if over then role_accent else role_display end if)
  end if
  stroke(c, 43, 775, edge - 43, 775, role_line)
  label(c, 43, 818, "Physical space free", text_label, role_ink)
  label(c, 297, 818, size_label(v.free), text_label, role_display)

  let x = edge + 43
  label(c, x, 154, "FOLDER LIMIT", text_ambient, role_ink)
  label(c, x, 222, "Disk capacity", text_reading, role_display)
  label(c, x, 311, "The limit covers machines and snapshots here.", text_label, role_ink)
  label(c, x, 362, "It excludes subfolders.", text_label, role_ink)
  step(c, x, 430, "New limit", limit_label(v.proposed), if v.proposed > 0 then "less" else "" end if,
       if v.proposed < 65536 then "more" else "" end if)
  stroke(c, x, 539, 957, 539, role_line)
  let mut preview = "No shared limit for this folder."
  if not fits(v) then
    preview = size_label(total - v.proposed * 1073741824) + " over this limit. Raise it or turn it off."
  else if v.proposed > 0 then
    preview = size_label(v.proposed * 1073741824 - total) + " left under the proposed limit."
  end if
  label(c, x, 592, preview, text_label, if fits(v) then role_display else role_accent end if)
  label(c, x, 665, "Sparse disks count at their full capacity.", text_label, role_ink)
  label(c, x, 713, "A limit does not reserve physical space.", text_label, role_ink)
  button(c, x, 779, if fits(v) then "apply" else "" end if, "Apply", "A", true)
  button(c, x + 222, 779, "back", "Back", "ESC", false)
  label(c, 43, 945, "Fission storage", text_label, role_ink)
  label(c, x, 945, "[   ]   Adjust limit       0   Turn off", text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

pub fn folder_target(v: folder_view, edge: i32, x: i32, y: i32) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  let pos = x - edge - 43
  if y >= 430 and y <= 495 then
    if pos >= 310 and pos <= 356 and v.proposed > 0 then return "less" end if
    if pos >= 367 and pos <= 413 and v.proposed < 65536 then return "more" end if
  else if y >= 779 and y <= 855 then
    if pos >= 0 and pos <= 192 and fits(v) then return "apply" end if
    if pos >= 222 and pos <= 414 then return "back" end if
  end if
  return ""
end fn

pub fn folder_key(key: i64) -> text
  if key == 27 then return "back" end if
  if key == 116 then return "theme" end if
  if key == 91 then return "less" end if
  if key == 93 then return "more" end if
  if key == 48 then return "off" end if
  if key == 97 then return "apply" end if
  return ""
end fn

# Keep a custom CLI limit exactly until the operator takes a step.
pub fn folder_action(v: folder_view, action: text) -> text
  if action == "back" or action == "cancel" then return action end if
  if action == "apply" and fits(v) then return "limit " + Convert.i64_to_text(v.proposed) end if
  if action == "off" then v.proposed = 0 end if
  if action == "less" or action == "more" then
    let mut next: i64 = 1
    while next < 65536 and next < v.proposed
      next = next * 2
    end while
    if action == "less" then
      v.proposed = next / 2
    else if next == v.proposed and next < 65536 then
      v.proposed = next * 2
    else
      v.proposed = next
    end if
  end if
  return ""
end fn
