# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_history_view

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.text
import lambda.surface.scene
import lambda.linux.display
import nildisplay
import fission_widgets
import fission_present

const page_size: i32 = 6

# The host supplies only detached display fields. This window has no
# guest handle and writes no decisions back to the host.
fn valid_header(fields: vec<text>) -> bool
  if vec_length(fields) != 2 then return false end if
  let guest = vec_get(fields, 0).unwrap()
  let source = vec_get(fields, 1).unwrap()
  if guest.len() != 10 or (source != "local" and source != "pipe") then return false end if
  let mut i: i64 = 0
  while i < 10
    let ch = byte_at(guest, i)
    if (ch < 48 or ch > 57) and (ch < 65 or ch > 70) then return false end if
    i = i + 1
  end while
  return true
end fn

# The live review and its detached record must agree on the key name.
pub fn reviewed_key(action: text) -> text
  if action == "key-up" then return "Up" end if
  if action == "key-down" then return "Down" end if
  if action == "key-left" then return "Left" end if
  if action == "key-right" then return "Right" end if
  if action == "key-esc" then return "Esc" end if
  if action == "key-enter" then return "Enter" end if
  return ""
end fn

fn valid_row(fields: vec<text>, pipe: bool) -> bool
  if vec_length(fields) != 5 then return false end if
  let stamp = vec_get(fields, 0).unwrap()
  if stamp.len() != 19 then return false end if
  let mut i: i64 = 0
  while i < 19
    let ch = byte_at(stamp, i)
    let expected = byte_at("0000-00-00 00:00:00", i)
    if expected == 48 then
      if ch < 48 or ch > 57 then return false end if
    else if expected != ch then return false end if
    i = i + 1
  end while
  let generation = vec_get(fields, 1).unwrap()
  let number = Convert.try_to_i64(generation).unwrap_or(0)
  if number < 1 or Convert.i64_to_text(number) != generation then return false end if
  let action = vec_get(fields, 2).unwrap()
  if action != "status" and action != "pause" and action != "resume" and action != "shutdown" then
    if not pipe or reviewed_key(action) == "" then return false end if
  end if
  let decision = vec_get(fields, 3).unwrap()
  let outcome = vec_get(fields, 4).unwrap()
  if decision == "allowed" then
    return outcome == "blocked" or outcome == "unconfirmed" or outcome == "completed" or
           (outcome == "requested" and action == "shutdown")
  end if
  return outcome == "none" and (decision == "pending" or decision == "denied" or
         decision == "expired" or decision == "cancelled")
end fn

fn draw_row(c: canvas, edge: i32, top: i32, fields: vec<text>)
  let decision = vec_get(fields, 3).unwrap()
  let outcome = vec_get(fields, 4).unwrap()
  let mut result = capitalize(outcome)
  if outcome == "none" then result = "No action" end if
  if decision == "pending" then result = "No result yet" end if
  if outcome == "requested" then result = "Power request sent" end if
  let y = top + 21
  stroke(c, 43, top, edge - 43, top, role_line)
  stroke(c, edge + 43, top, 957, top, role_line)
  label(c, 43, y, vec_get(fields, 0).unwrap(), text_label, role_ink)
  let action = vec_get(fields, 2).unwrap()
  let key = reviewed_key(action)
  label(c, 219, y, if key == "" then capitalize(action) else key + " key" end if, text_label, role_display)
  label(c, 320, y, vec_get(fields, 1).unwrap(), text_label, role_ink)
  let mark = if decision == "allowed" then role_accent else role_ink end if
  c.page = ring(c.page, depth_surface, mark, edge + 49, y + 12, 7, false)
  if decision == "allowed" then
    c.page = fill(c.page, depth_surface, mark, edge + 47, y + 9, 4, 6)
  end if
  label(c, edge + 66, y, capitalize(decision), text_label, role_display)
  label(c, edge + 265, y, result, text_label, role_ink)
end fn

fn draw_history(output: i64, edge: i32, lines: vec<text>, allowed: i64,
                offset: i32, dark: bool, hover: text) -> text
  let c = desk_frame(edge, dark, hover)
  let total = vec_length(lines) - 1
  let header = split(vec_get(lines, 0).unwrap(), "|")
  let source = if vec_get(header, 1).unwrap() == "local" then "Local model" else "Local request pipe" end if
  let x = edge + 43
  label(c, 43, 154, "SESSION RECORD", text_ambient, role_ink)
  label(c, 43, 213, "Assistant history", text_reading, role_display)
  label(c, x, 154, "OPERATOR REVIEW", text_ambient, role_ink)
  let count = Convert.i64_to_text(total as i64)
  let suffix = if total == 1 then " request" else " requests" end if
  label(c, x, 213, count + suffix + "   /   " + Convert.i64_to_text(allowed) + " allowed", text_reading, role_display)
  label(c, 43, 316, "TIME   /   UTC", text_ambient, role_ink)
  label(c, 219, 316, "ACTION", text_ambient, role_ink)
  label(c, 320, 316, "GENERATION", text_ambient, role_ink)
  label(c, x, 316, "DECISION", text_ambient, role_ink)
  label(c, edge + 265, 316, "GUEST RESULT", text_ambient, role_ink)

  let mut row: i32 = 0
  while row < page_size and row + offset < total
    let fields = split(vec_get(lines, total - offset - row).unwrap(), "|")
    draw_row(c, edge, 358 + row * 66, fields)
    row = row + 1
  end while
  if total == 0 then
    stroke(c, 43, 358, edge - 43, 358, role_line)
    stroke(c, x, 358, 957, 358, role_line)
    label(c, 43, 407, "No assistant requests were recorded.", text_label, role_ink)
  end if
  let newer = if offset > 0 then "newer" else "" end if
  let older = if offset + page_size < total then "older" else "" end if
  button(c, 43, 786, newer, "Newer", "N", false)
  button(c, 265, 786, older, "Older", "O", false)
  let page = Convert.i64_to_text((offset / page_size + 1) as i64)
  let pages = Convert.i64_to_text(((total + page_size - 1) / page_size) as i64)
  if total > 0 then label(c, x, 810, "Page " + page + " of " + pages, text_label, role_ink) end if
  button(c, edge + 265, 786, "close", "Close", "ESC", true)
  label(c, 43, 945, "Guest " + vec_get(header, 0).unwrap() + "   /   " + source, text_label, role_ink)
  label(c, x, 945, "Read only   /   Newest first", text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn history_target(edge: i32, x: i32, y: i32) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  if y >= 786 and y <= 862 then
    if x >= 43 and x <= 235 then return "newer" end if
    if x >= 265 and x <= 457 then return "older" end if
    if x >= edge + 265 and x <= edge + 457 then return "close" end if
  end if
  return ""
end fn

pub fn show_history(session: i64, output: i64, edge: i32, path: text, once: bool) -> text
  let read = read_regular_bytes(path, 20480)
  if read.is_error() then return "Cannot read the session record." end if
  let lines = vec_new<text>()
  let mut line = ""
  for ch in read.unwrap()
    let code = ch as i64
    if code == 10 then
      if vec_length(lines) >= 256 then return "Too many assistant requests." end if
      let _ = vec_push(lines, line)
      line = ""
    else
      if code < 32 or code > 126 or line.len() >= 78 then return "Invalid session record." end if
      line = line + from_byte(code)
    end if
  end for
  let _ = vec_push(lines, line)
  let header = split(vec_get(lines, 0).unwrap(), "|")
  if edge != 500 or not valid_header(header) then
    return "Invalid session header."
  end if
  let pipe = vec_get(header, 1).unwrap() == "pipe"
  let total = vec_length(lines) - 1
  let mut index: i32 = 1
  let mut allowed: i64 = 0
  while index <= total
    let fields = split(vec_get(lines, index).unwrap(), "|")
    if not valid_row(fields, pipe) then return "Invalid assistant request record." end if
    if vec_get(fields, 3).unwrap() == "allowed" then allowed = allowed + 1 end if
    index = index + 1
  end while
  let mut offset: i32 = 0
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
      let issue = draw_history(output, edge, lines, allowed, offset, dark, hover)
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
      dirty = true
    else if not suspended then
      if kind == ND_POINTER_MOVED or kind == ND_POINTER_PRESSED or kind == ND_POINTER_RELEASED then
        let x = dp_event_field(handle, "x_thousandths").unwrap_or(-1) as i32
        let y = dp_event_field(handle, "y_thousandths").unwrap_or(-1) as i32
        let target = history_target(edge, x, y)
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
          if key == 27 then action = "close" end if
          if key == 110 then action = "newer" end if
          if key == 111 then action = "older" end if
          if key == 116 then action = "theme" end if
        end if
      end if
    end if
    let released = dp_release_event(handle)
    if released.is_error() then return released.unwrap_error() end if
    if action == "close" then return "" end if
    if action == "theme" then
      dark = not dark
      dirty = true
    else if action == "older" and offset + page_size < total then
      offset = offset + page_size
      dirty = true
    else if action == "newer" and offset > 0 then
      offset = offset - page_size
      dirty = true
    end if
  end while
  return ""
end fn
