# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_catalogue_view

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.text
import lambda.surface.scene
import lambda.linux.display
import nildisplay
import fission_widgets
import fission_present

# This page receives only the public result of a complete placement.
# Neither the inventory handle nor any guest operation crosses the display.
fn valid_record(parts: vec<text>, edge: i32) -> bool
  if edge != 500 then return false end if
  if vec_length(parts) == 6 then
    if vec_get(parts, 5).unwrap() != "browse" then return false end if
  else if vec_length(parts) != 5 then
    return false
  end if
  if vec_get(parts, 2).unwrap() != "500" or
     vec_get(parts, 3).unwrap() != "org.anomalous.fission.status" or
     vec_get(parts, 4).unwrap() != "org.anomalous.fission.lifecycle" then return false end if
  let revision = vec_get(parts, 0).unwrap()
  let number = Convert.try_to_i64(revision).unwrap_or(0)
  if number < 1 or Convert.i64_to_text(number) != revision then return false end if
  let digest = vec_get(parts, 1).unwrap()
  if digest.len() != 64 then return false end if
  let mut i: i64 = 0
  while i < 64
    let ch = byte_at(digest, i)
    if (ch < 48 or ch > 57) and (ch < 97 or ch > 102) then return false end if
    i = i + 1
  end while
  return true
end fn

fn card_icon(c: canvas, y: i32, status: bool)
  c.page = corner_marks(c.page, depth_surface, role_line, 43, y, 90, 144, 10)
  let mid = y + 72
  if status then
    stroke(c, 57, mid, 73, mid, role_ink)
    stroke(c, 73, mid, 82, mid - 31, role_accent)
    stroke(c, 82, mid - 31, 94, mid + 31, role_accent)
    stroke(c, 94, mid + 31, 103, mid, role_accent)
    stroke(c, 103, mid, 119, mid, role_ink)
  else
    stroke(c, 65, mid - 23, 65, mid + 23, role_accent)
    stroke(c, 65, mid + 23, 86, mid, role_accent)
    stroke(c, 86, mid, 65, mid - 23, role_accent)
    c.page = fill(c.page, depth_surface, role_ink, 98, mid - 22, 3, 45)
    c.page = fill(c.page, depth_surface, role_ink, 107, mid - 22, 3, 45)
  end if
end fn

fn draw_catalogue(output: i64, edge: i32, revision: text, digest: text, browse: bool, dark: bool, hover: text) -> text
  let c = desk_frame(edge, dark, hover)
  label(c, 43, 154, "FISSION CATALOGUE", text_ambient, role_ink)
  label(c, 43, 222, "Guest overview", text_reading, role_display)
  label(c, 43, 305, "Two cards open together for the guest you choose.", text_label, role_ink)
  stroke(c, 43, 385, edge - 43, 385, role_line)
  card_icon(c, 445, true)
  label(c, 159, 456, "Guest status", text_reading, role_display)
  label(c, 159, 531, "See whether the guest is running or paused.", text_label, role_ink)
  stroke(c, 43, 636, edge - 43, 636, role_line)
  card_icon(c, 691, false)
  label(c, 159, 702, "Guest lifecycle", text_reading, role_display)
  label(c, 159, 777, "Start, pause, resume or shut down the guest.", text_label, role_ink)

  let x = edge + 43
  label(c, x, 154, "INSTALLED BUILD", text_ambient, role_ink)
  label(c, x, 222, "Fission   /   v1-rc.1", text_reading, role_display)
  label(c, x, 305, "Local catalogue revision   " + revision, text_label, role_ink)
  stroke(c, x, 385, 957, 385, role_line)
  label(c, x, 445, "BUILD FINGERPRINT   /   SHA-256", text_ambient, role_ink)
  label(c, x, 505, substring(digest, 0, 32), text_label, role_display)
  label(c, x, 548, substring(digest, 32, 32), text_label, role_display)
  stroke(c, x, 636, 957, 636, role_line)
  if browse then
    sized_button(c, x, 682, 414, "library", "Machine library", "L", true)
    button(c, x, 779, "open", "Open image", "O", false)
  else
    label(c, x, 692, "Opening setup does not start a guest.", text_label, role_ink)
    button(c, x, 779, "open", "Open overview", "O", true)
  end if
  button(c, x + 222, 779, "cancel", "Cancel", "ESC", false)
  label(c, 43, 945, "Personal catalogue", text_label, role_ink)
  label(c, x, 945, "Guest actions require separate approval.", text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn catalogue_target(edge: i32, x: i32, y: i32, browse: bool) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  if browse and x >= edge + 43 and x <= edge + 457 and y >= 682 and y <= 758 then return "library" end if
  if y >= 779 and y <= 855 then
    if x >= edge + 43 and x <= edge + 235 then return "open" end if
    if x >= edge + 265 and x <= edge + 457 then return "cancel" end if
  end if
  return ""
end fn

pub fn show_catalogue(session: i64, output: i64, edge: i32, path: text, once: bool) -> text
  let read = read_regular_bytes(path, 192)
  if read.is_error() then return "Cannot read the catalogue placement." end if
  let data = read.unwrap()
  let mut record = ""
  for ch in data
    let code = ch as i64
    if code < 32 or code > 126 then return "Invalid catalogue placement." end if
    record = record + from_byte(code)
  end for
  let parts = split(record, "|")
  if not valid_record(parts, edge) then return "Invalid catalogue placement." end if
  let revision = vec_get(parts, 0).unwrap()
  let digest = vec_get(parts, 1).unwrap()
  let browse = vec_length(parts) == 6
  let mut dark = false
  let mut hover = ""
  let mut pressed = ""
  let mut held: i64 = 0
  let mut dirty = true
  let mut suspended = false
  while true
    if dirty and not suspended then
      let theme = set_theme(output, dark)
      if theme != "" then return theme end if
      let issue = draw_catalogue(output, edge, revision, digest, browse, dark, hover)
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
      action = "cancel"
    else if kind == ND_SESSION_SUSPENDED or kind == ND_SESSION_RESUMED or kind == ND_OUTPUT_CHANGED then
      if kind != ND_OUTPUT_CHANGED then suspended = kind == ND_SESSION_SUSPENDED end if
      pressed = ""
      held = 0
      dirty = true
    else if not suspended then
      if kind == ND_POINTER_MOVED or kind == ND_POINTER_PRESSED or kind == ND_POINTER_RELEASED then
        let x = dp_event_field(handle, "x_thousandths").unwrap_or(-1) as i32
        let y = dp_event_field(handle, "y_thousandths").unwrap_or(-1) as i32
        let target = catalogue_target(edge, x, y, browse)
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
      else if kind == ND_KEY_PRESSED or kind == ND_KEY_RELEASED then
        let key = dp_event_field(handle, "keycode").unwrap_or(0)
        if kind == ND_KEY_RELEASED then
          if held == key then held = 0 end if
        else if held == 0 and dp_event_field(handle, "modifiers").unwrap_or(0) % 4096 == 0 then
          held = key
          if key == 27 then action = "cancel" end if
          if browse and key == 108 then action = "library" end if
          if key == 111 then action = "open" end if
          if key == 116 then action = "theme" end if
        end if
      end if
    end if
    let released = dp_release_event(handle)
    if released.is_error() then return released.unwrap_error() end if
    if action == "open" or action == "library" or action == "cancel" then
      writeln(action)
      return ""
    end if
    if action == "theme" then
      dark = not dark
      dirty = true
    end if
  end while
  return ""
end fn
