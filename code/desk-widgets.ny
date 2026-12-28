# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_widgets

import nil.std.core
import nil.std.collections
import lambda.surface.scene

pub struct canvas
  page: Scene
  words: vec<text>
  hover: text
end struct

pub fn label(c: canvas, x: i32, y: i32, value: text, size: i32, role: i32)
  let handle = vec_length(c.words)
  let _ = vec_push(c.words, value)
  c.page = text_at(c.page, depth_surface, role, x, y, handle, value.len(), size)
end fn

pub fn stroke(c: canvas, x: i32, y: i32, x2: i32, y2: i32, role: i32)
  c.page = line(c.page, depth_surface, role, x, y, x2, y2, false)
end fn

fn lozenge(c: canvas, x: i32, y: i32, role: i32)
  stroke(c, x, y - 45, x + 61, y, role)
  stroke(c, x + 61, y, x, y + 45, role)
  stroke(c, x, y + 45, x - 61, y, role)
  stroke(c, x - 61, y, x, y - 45, role)
end fn

# Three planes of the disposable machine. Lift the live plane while running.
pub fn machine(c: canvas, running: bool)
  let raised = if running then 310 else 330 end if
  c.page = corner_marks(c.page, depth_surface, role_line, 43, 228, 173, 258, 10)
  lozenge(c, 129, 398, role_ink)
  lozenge(c, 129, 388, role_ink)
  lozenge(c, 129, 359, role_line)
  c.page = line(c.page, depth_surface, role_line, 68, raised, 68, 392, true)
  c.page = line(c.page, depth_surface, role_line, 190, raised, 190, 392, true)
  c.page = line(c.page, depth_surface, role_line, 129, raised + 45, 129, 430, true)
  lozenge(c, 129, raised, role_accent)
  lozenge(c, 129, raised + 6, role_accent)
  if running then
    stroke(c, 125, raised - 10, 125, raised + 10, role_accent)
    stroke(c, 125, raised + 10, 136, raised, role_accent)
    stroke(c, 136, raised, 125, raised - 10, role_accent)
  else
    c.page = fill(c.page, depth_surface, role_accent, 124, raised - 8, 3, 18)
    c.page = fill(c.page, depth_surface, role_accent, 131, raised - 8, 3, 18)
  end if
end fn

pub fn step(c: canvas, x: i32, y: i32, name: text, value: text, less: text, more: text)
  label(c, x, y + 20, name, text_label, role_ink)
  label(c, x + 159, y + 20, value, text_label, role_display)
  for side in [0, 1]
    let left = x + 310 + (side as i32) * 57
    let action = if side == 0 then less else more end if
    let mut ink = if c.hover == action then role_accent else role_display end if
    if action == "" then ink = role_ink_dim end if
    c.page = corner_marks(c.page, depth_surface, if c.hover == action and action != "" then ink else role_line end if,
                          left, y, 46, 65, 8)
    stroke(c, left + 16, y + 32, left + 30, y + 32, ink)
    if side == 1 then stroke(c, left + 23, y + 21, left + 23, y + 43, ink) end if
  end for
end fn

pub fn button(c: canvas, left: i32, top: i32, action: text, title: text, key: text, solid: bool)
  sized_button(c, left, top, 192, action, title, key, solid)
end fn

pub fn sized_button(c: canvas, left: i32, top: i32, width: i32, action: text, title: text, key: text, solid: bool)
  let active = c.hover == action and action != ""
  let mut ink = role_display
  let mut border = if active then role_display else role_line end if
  if action == "" then ink = role_ink_dim end if
  if solid and action != "" then
    ink = role_field
    border = if active then role_accent else role_display end if
    c.page = fill(c.page, depth_surface, border, left, top, width, 76)
  else
    stroke(c, left, top, left + width, top, border)
    stroke(c, left, top + 76, left + width, top + 76, border)
    stroke(c, left, top, left, top + 76, border)
    stroke(c, left + width, top, left + width, top + 76, border)
  end if
  label(c, left + 16, top + 25, title, text_label, ink)
  label(c, left + width - 38, top + 28, key, text_ambient, ink)
end fn

pub fn desk_chrome(edge: i32, dark: bool, hover: text, shortcuts: bool) -> canvas
  let c = canvas { page: new_scene(1000, 1000), words: vec_new<text>(), hover: hover }
  c.page = fill(c.page, depth_surface, role_field, 0, 0, 1000, 1000)
  stroke(c, 0, 100, 1000, 100, role_line)
  if edge > 0 then stroke(c, edge, 100, edge, 914, role_line) end if
  stroke(c, 0, 914, 1000, 914, role_line)
  c.page = fill(c.page, depth_surface, role_display, 43, 31, 5, 37)
  c.page = fill(c.page, depth_surface, role_display, 51, 31, 15, 7)
  c.page = fill(c.page, depth_surface, role_accent, 51, 46, 10, 7)
  label(c, 80, 24, "Fission", text_reading, role_display)
  label(c, 193, 37, "Virtual machines", text_label, role_ink)
  let theme_ink = if hover == "theme" then role_accent else role_ink end if
  c.page = ring(c.page, depth_surface, theme_ink, 861, 50, 10, false)
  stroke(c, 861, 40, 861, 60, theme_ink)
  label(c, 878, 37, if dark then "Light" else "Dark" end if, text_label, theme_ink)
  if shortcuts then label(c, 945, 39, "T", text_ambient, role_ink) end if
  return c
end fn

pub fn desk_frame(edge: i32, dark: bool, hover: text) -> canvas
  return desk_chrome(edge, dark, hover, true)
end fn
