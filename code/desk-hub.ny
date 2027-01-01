# Copyright (C) MMVIII - MMXXVII Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_hub_view

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.text
import lambda.surface.scene
import lambda.linux.display
import nildisplay
import fission_widgets
import fission_present

# Rows are labels only. Every review refers to a slot on the page the
# operator saw. The host independently reconstructs that page.
struct hub_row
  platform: text
  title: text
  kind: text
  action: text
end struct

struct hub_page
  category: text
  page: i32
  dark: bool
  rows: vec<hub_row>
  visible: vec<hub_row>
end struct

fn family(s: text) -> bool
  return s == "linux" or s == "windows" or s == "anomalous" or s == "android" or s == "ios" or s == "macos"
end fn

fn family_title(s: text) -> text
  if s == "ios" then return "iOS" end if
  if s == "macos" then return "macOS" end if
  return capitalize(s)
end fn

fn filter_hub(v: hub_page, name: text)
  v.category = name
  v.page = 1
  v.visible = vec_new<hub_row>()
  let mut i: i32 = 0
  while i < vec_length(v.rows)
    let item = vec_get(v.rows, i).unwrap()
    if name == "all" or name == item.platform then
      let _ = vec_push(v.visible, item)
    end if
    i = i + 1
  end while
end fn

fn pages(v: hub_page) -> i32
  let n = vec_length(v.visible)
  return if n == 0 then 1 else (n + 5) / 6 end if
end fn

fn num(n: i32) -> text
  return Convert.i64_to_text(n as i64)
end fn

fn sdk_device(item: hub_row) -> bool
  return item.platform == "android" and item.kind == "SDK" and item.action == "Emulator"
end fn

fn hub_slot(v: hub_page, slot: i32, secondary: bool) -> text
  let i = (v.page - 1) * 6 + slot
  if slot < 0 or slot > 5 or i >= vec_length(v.visible) then return "" end if
  if not secondary then return "review " + num(slot + 1) end if
  let item = vec_get(v.visible, i).unwrap()
  if sdk_device(item) then return "deploy " + num(slot + 1) end if
  return "forget " + num(slot + 1)
end fn

fn hub_tab(c: canvas, x: i32, width: i32, name: text, key: text, v: hub_page)
  let active = v.category == name
  let ink = if active or c.hover == name then role_display else role_ink end if
  label(c, x + 8, 233, family_title(name), text_label, ink)
  label(c, x + width - 21, 237, key, text_ambient, ink)
  if active or c.hover == name then
    c.page = fill(c.page, depth_surface, if active then role_accent else role_ink end if, x, 278, width, 4)
  end if
end fn

fn draw_hub(output: i64, v: hub_page, hover: text) -> text
  let c = desk_chrome(0, v.dark, hover, true)
  label(c, 43, 116, "Development hub", text_reading, role_display)
  label(c, 43, 173, "Local machines, installers and SDK images", text_label, role_ink)
  sized_button(c, 580, 127, 171, "library", "Library", "B", false)
  button(c, 765, 127, "add", "Add image", "O", true)
  stroke(c, 43, 280, 957, 280, role_line)
  hub_tab(c, 43, 87, "all", "0", v)
  hub_tab(c, 148, 104, "linux", "L", v)
  hub_tab(c, 270, 151, "anomalous", "A", v)
  hub_tab(c, 439, 128, "windows", "W", v)
  hub_tab(c, 585, 125, "android", "D", v)
  hub_tab(c, 728, 110, "macos", "M", v)
  hub_tab(c, 856, 101, "ios", "I", v)
  label(c, 91, 301, "IMAGE", text_ambient, role_ink)
  label(c, 493, 301, "PLATFORM", text_ambient, role_ink)
  label(c, 631, 301, "SOURCE", text_ambient, role_ink)
  label(c, 745, 301, "OPEN", text_ambient, role_ink)
  let total = vec_length(v.visible)
  let offset = (v.page - 1) * 6
  let mut can_install = false
  let mut i: i32 = 0
  while i < 6 and i + offset < total
    let item = vec_get(v.visible, i + offset).unwrap()
    let y = 338 + 70 * i
    let active = hover == "review " + num(i + 1)
    stroke(c, 43, y, 957, y, role_line)
    if active then c.page = fill(c.page, depth_surface, role_accent, 43, y + 9, 3, 50) end if
    label(c, 58, y + 24, num(i + 1), text_ambient, role_ink)
    if item.title.len() > 32 then
      label(c, 91, y + 24, item.title, text_ambient, role_display)
    else
      label(c, 91, y + 20, item.title, text_label, role_display)
    end if
    label(c, 493, y + 20, family_title(item.platform), text_label, role_ink)
    label(c, 631, y + 20, item.kind, text_label, role_ink)
    let ready = item.action == "Setup" or item.action == "Emulator"
    label(c, 745, y + 20, item.action, text_label,
          if active then role_accent else if ready then role_display else role_ink end if)
    if sdk_device(item) then
      can_install = true
      label(c, 881, y + 20, "Install APK", text_label,
            if hover == "deploy " + num(i + 1) then role_accent else role_display end if)
    else
      label(c, 889, y + 20, "Forget", text_label, if hover == "forget " + num(i + 1) then role_accent else role_ink end if)
    end if
    i = i + 1
  end while
  if total == 0 then
    stroke(c, 43, 338, 957, 338, role_line)
    label(c, 91, 432, "No images here yet", text_reading, role_display)
    let tip = if v.category == "ios" then "Add a reference here. Simulator and device testing need a Mac with Xcode."
              else if v.category == "macos" then "Add a reference here. Running macOS needs a compatible Mac."
              else if v.category == "android" then "Install an x86_64 Android SDK image, or add a PC installer."
              else "Add a disk, installer or saved machine. Its files stay where they are." end if
    label(c, 91, 515, tip, text_label, role_ink)
  end if
  sized_button(c, 43, 792, 140, if v.page > 1 then "previous" else "" end if, "Previous", "P", false)
  sized_button(c, 200, 792, 140, if v.page < pages(v) then "next" else "" end if, "Next", "N", false)
  label(c, 373, 815, "Page " + num(v.page) + " of " + num(pages(v)), text_label, role_ink)
  sized_button(c, 627, 792, 155, "refresh", "Refresh", "R", false)
  sized_button(c, 802, 792, 155, "close", "Close", "ESC", false)
  label(c, 43, 945, num(total) + if total == 1 then " image" else " images" end if, text_label, role_ink)
  if can_install then
    label(c, 474, 945, "Shift + row number to install an APK on an SDK device.", text_label, role_ink)
  else
    label(c, 528, 945, "Choose a row to review. Forget keeps the file.", text_label, role_ink)
  end if
  return present_desk(output, c.page, c.words)
end fn

fn hub_target(v: hub_page, x: i32, y: i32) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  if x < 43 or x > 957 then return "" end if
  if y >= 127 and y <= 203 then
    if x >= 765 then return "add" end if
    if x >= 580 and x <= 751 then return "library" end if
  end if
  if y >= 215 and y <= 282 then
    if x <= 130 then return "all" end if
    if x >= 148 and x <= 252 then return "linux" end if
    if x >= 270 and x <= 421 then return "anomalous" end if
    if x >= 439 and x <= 567 then return "windows" end if
    if x >= 585 and x <= 710 then return "android" end if
    if x >= 728 and x <= 838 then return "macos" end if
    if x >= 856 then return "ios" end if
  end if
  if y >= 338 and y < 758 then return hub_slot(v, (y - 338) / 70, x >= 876) end if
  if y >= 792 and y <= 868 then
    if x <= 183 and v.page > 1 then return "previous" end if
    if x >= 200 and x <= 340 and v.page < pages(v) then return "next" end if
    if x >= 627 and x <= 782 then return "refresh" end if
    if x >= 802 then return "close" end if
  end if
  return ""
end fn

fn hub_key(v: hub_page, key: i64) -> text
  if key == 27 then return "close" end if
  if key == 116 then return "theme" end if
  if key == 114 then return "refresh" end if
  if key == 111 then return "add" end if
  if key == 98 then return "library" end if
  if key == 110 and v.page < pages(v) then return "next" end if
  if key == 112 and v.page > 1 then return "previous" end if
  if key >= 49 and key <= 54 then return hub_slot(v, (key - 49) as i32, false) end if
  if key == 48 then return "all" end if
  if key == 108 then return "linux" end if
  if key == 97 then return "anomalous" end if
  if key == 119 then return "windows" end if
  if key == 100 then return "android" end if
  if key == 109 then return "macos" end if
  if key == 105 then return "ios" end if
  return ""
end fn

pub fn show_hub(session: i64, output: i64, edge: i32, path: text, once: bool) -> text
  let read = read_regular_bytes(path, 32768)
  if read.is_error() or edge != 500 then return "Cannot read the development hub." end if
  let mut data = ""
  for ch in read.unwrap()
    let code = ch as i64
    if code != 10 and (code < 32 or code > 126) then return "Invalid hub data." end if
    data = data + from_byte(code)
  end for
  let lines = split(data, "\n")
  let fields = split(vec_get(lines, 0).unwrap_or(""), "|")
  if vec_length(fields) != 3 or vec_length(lines) > 257 then return "Invalid hub header." end if
  let category = vec_get(fields, 0).unwrap()
  let page = Convert.try_to_i64(vec_get(fields, 1).unwrap()).unwrap_or(0)
  let theme = vec_get(fields, 2).unwrap()
  if (category != "all" and not family(category)) or (theme != "0" and theme != "1") then
    return "Invalid hub view."
  end if
  let v = hub_page { category: category, page: 1, dark: theme == "1",
                     rows: vec_new<hub_row>(), visible: vec_new<hub_row>() }
  let mut index: i32 = 1
  while index < vec_length(lines)
    let row = split(vec_get(lines, index).unwrap(), "|")
    if vec_length(row) != 4 or not family(vec_get(row, 0).unwrap_or("")) then return "Invalid hub row." end if
    let title = vec_get(row, 1).unwrap()
    let kind = vec_get(row, 2).unwrap()
    let action = vec_get(row, 3).unwrap()
    if title.len() < 1 or title.len() > 42 or kind.len() > 10 or action.len() > 12 then return "Invalid hub label." end if
    let _ = vec_push(v.rows, hub_row { platform: vec_get(row, 0).unwrap(), title: title, kind: kind, action: action })
    index = index + 1
  end while
  filter_hub(v, category)
  if page < 1 or page > (pages(v) as i64) then return "Invalid hub page." end if
  v.page = page as i32
  let mut hover = ""
  let mut pressed = ""
  let mut held: i64 = 0
  let mut dirty = true
  let mut suspended = false
  while true
    if dirty and not suspended then
      let themed = set_theme(output, v.dark)
      if themed != "" then return themed end if
      let issue = draw_hub(output, v, hover)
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
        let target = hub_target(v, x, y)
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
        let mods = dp_event_field(handle, "modifiers").unwrap_or(-1) % 4096
        let repeated = dp_event_field(handle, "key_repeat").unwrap_or(0) == 1
        if kind == ND_KEY_RELEASED then
          if held == key then held = 0 end if
        else if not repeated and held == 0 and mods == 0 then
          held = key
          action = hub_key(v, key)
        else if not repeated and held == 0 and mods >= 1 and mods <= 3 and key >= 49 and key <= 54 then
          # Shift alone may open the APK picker. It never forgets a file.
          held = key
          let slot = (key - 49) as i32
          let index = (v.page - 1) * 6 + slot
          if index < vec_length(v.visible) and sdk_device(vec_get(v.visible, index).unwrap()) then
            action = "deploy " + num(slot + 1)
          end if
        end if
      end if
    end if
    let released = dp_release_event(handle)
    if released.is_error() then return released.unwrap_error() end if
    if action == "" then continue end if
    if action == "close" then
      writeln("cancel")
      return ""
    else if action == "theme" then
      v.dark = not v.dark
    else if action == "all" or family(action) then
      filter_hub(v, action)
    else if action == "previous" then
      v.page = v.page - 1
    else if action == "next" then
      v.page = v.page + 1
    else
      let flag = if v.dark then " 1" else " 0" end if
      writeln(action + " " + v.category + " " + num(v.page) + flag)
      return ""
    end if
    pressed = ""
    hover = ""
    dirty = true
  end while
  return ""
end fn
