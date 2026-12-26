# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_desk

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.system
import nil.std.text
import lambda.surface.scene
import lambda.linux.display
import nildisplay
import fission_layout
import fission_present

# The private snapshot contains fixed display fields. A response names the
# revision actually on screen, never a path, caller, guest or capability.
struct panel
  revision: text
  profile: text
  memory: text
  cpus: text
  engine: text
  state: text
  review: text
  seconds: text
  notice: text
  pipe: text
  target: text
  generation: text
end struct

fn snapshot(parts: vec<text>) -> panel
  return panel {
    revision: vec_get(parts, 0).unwrap(), profile: vec_get(parts, 1).unwrap(),
    memory: vec_get(parts, 2).unwrap(), cpus: vec_get(parts, 3).unwrap(),
    engine: vec_get(parts, 4).unwrap(), state: vec_get(parts, 5).unwrap(),
    review: vec_get(parts, 6).unwrap(), seconds: vec_get(parts, 7).unwrap(),
    notice: vec_get(parts, 8).unwrap(), pipe: vec_get(parts, 9).unwrap(),
    target: vec_get(parts, 10).unwrap(), generation: vec_get(parts, 11).unwrap()
  }
end fn

struct canvas
  page: Scene
  words: vec<text>
  hover: text
end struct

struct composer
  editing: bool
  draft: text
  submitted: text
end struct

fn label(c: canvas, x: i32, y: i32, value: text, size: i32, role: i32)
  let handle = vec_length(c.words)
  let _ = vec_push(c.words, value)
  c.page = text_at(c.page, depth_surface, role, x, y, handle, value.len(), size)
end fn

fn stroke(c: canvas, x: i32, y: i32, x2: i32, y2: i32, role: i32)
  c.page = line(c.page, depth_surface, role, x, y, x2, y2, false)
end fn

fn lozenge(c: canvas, x: i32, y: i32, role: i32)
  stroke(c, x, y - 45, x + 61, y, role)
  stroke(c, x + 61, y, x, y + 45, role)
  stroke(c, x, y + 45, x - 61, y, role)
  stroke(c, x - 61, y, x, y - 45, role)
end fn

# Three planes of the disposable machine. Lift the live plane while running.
fn machine(c: canvas, running: bool)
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

fn row(c: canvas, edge: i32, y: i32, name: text, value: text)
  stroke(c, 43, y, edge - 43, y, role_line)
  label(c, 43, y + 23, name, text_label, role_ink)
  label(c, 247, y + 23, value, text_label, role_display)
end fn

fn guest(c: canvas, p: panel, edge: i32)
  let live = p.state == "running"
  label(c, 43, 154, "GUEST STATUS", text_ambient, role_ink)
  machine(c, live)
  let mut name = "Anomalous"
  let mut disk = "Raw disk"
  if p.profile == "lambda" then
    name = "Lambda"
    disk = "QCOW2 disk"
  else if p.profile == "iso" then
    name = "Boot CD"
    disk = "ISO image"
  end if
  label(c, 247, 270, name, text_reading, role_display)
  label(c, 247, 333, disk + "   /   x86-64", text_label, role_ink)
  c.page = ring(c.page, depth_surface, role_accent, 252, 405, 7, false)
  c.page = fill(c.page, depth_surface, role_accent, 250, 402, 4, 6)
  let mut state = if live then "Running" else "Paused" end if
  if p.state == "prelaunch" then state = "Starting" end if
  label(c, 267, 392, state, text_label, role_ink)
  row(c, edge, 545, "Processors", p.cpus + if p.cpus == "1" then " vCPU" else " vCPUs" end if)
  row(c, edge, 613, "Memory", p.memory + " MiB")
  row(c, edge, 681, "Acceleration", if p.engine == "kvm" then "KVM" else "TCG" end if)
  row(c, edge, 749, "Network", "Disconnected")
  row(c, edge, 817, "Storage", if p.profile == "iso" then "Read only" else "Temporary overlay" end if)
end fn

fn button(c: canvas, left: i32, top: i32, action: text, title: text, key: text, solid: bool)
  let active = c.hover == action and action != ""
  let mut ink = role_display
  let mut border = if active then role_display else role_line end if
  if action == "" then ink = role_ink_dim end if
  if solid and action != "" then
    ink = role_field
    border = if active then role_accent else role_display end if
    c.page = fill(c.page, depth_surface, border, left, top, 192, 76)
  else
    stroke(c, left, top, left + 192, top, border)
    stroke(c, left, top + 76, left + 192, top + 76, border)
    stroke(c, left, top, left, top + 76, border)
    stroke(c, left + 192, top, left + 192, top + 76, border)
  end if
  label(c, left + 16, top + 25, title, text_label, ink)
  label(c, left + 154, top + 28, key, text_ambient, ink)
end fn

fn operation(p: panel) -> text
  if p.state == "running" then return "pause" end if
  return "resume"
end fn

fn question(action: text) -> text
  if action == "pause" then return "Pause this guest?" end if
  if action == "resume" then return "Resume this guest?" end if
  if action == "status" then return "Share guest status?" end if
  return "End this session?"
end fn

fn consequence(action: text) -> text
  if action == "pause" then return "Execution stops until you resume." end if
  if action == "resume" then return "Execution continues from the paused state." end if
  if action == "status" then return "Share only whether the guest is running or paused." end if
  return "The guest will stop and all changes will be lost."
end fn

fn local_input(c: canvas, p: panel, x: i32, entry: composer)
  if p.pipe == "busy" then
    label(c, x, 607, "Reading your request", text_reading, role_display)
    label(c, x, 677, "The guest stays under your control.", text_label, role_ink)
    button(c, x + 222, 732, "deny", "Cancel", "ESC", false)
    return
  end if
  label(c, x, 595, "Ask Fission", text_reading, role_display)
  label(c, x, 660, "Ask to pause, resume, check status or end this session.", text_label, role_ink)
  let mut ink = role_line
  if entry.editing or c.hover == "edit" then ink = role_accent end if
  let top = 718
  stroke(c, x, top + 67, x + 301, top + 67, ink)
  let mut visible = entry.draft
  if visible.len() > 29 then
    visible = "..." + substring(visible, (visible.len() - 26) as i64, 26)
  end if
  if entry.editing then visible = visible + "|" end if
  if visible == "" then
    label(c, x, top + 19, "Pause this guest", text_label, role_ink_dim)
  else
    label(c, x, top + 19, visible, text_label, role_display)
  end if
  let mut shade = role_ink
  if c.hover == "submit" then shade = role_accent end if
  c.page = fill(c.page, depth_surface, shade, x + 318, top, 96, 67)
  label(c, x + 337, top + 20, "Ask", text_label, role_field)
  label(c, x + 376, top + 23, "ENTER", text_ambient, role_field)
  let mut note = p.notice
  if entry.editing then
    note = "Only your words go to the model. Esc clears the field."
  else if note == "-" then
    note = "Press / to type. Every action needs your approval."
  end if
  label(c, x, 838, note, text_label, role_ink)
end fn

fn controls(c: canvas, p: panel, edge: i32, entry: composer)
  let x = edge + 43
  let idle = p.review == "none"
  let embedded = p.pipe == "local" or p.pipe == "busy"
  let enabled = idle and p.state != "prelaunch" and p.pipe != "busy"
  let local = p.review == "end"
  label(c, x, 154, "SESSION CONTROLS", text_ambient, role_ink)
  label(c, x, 222, "Virtual machine", text_reading, role_display)
  label(c, x, 294, "Ending this session discards all guest changes.", text_label, role_ink)
  button(c, x, 365, if enabled then operation(p) else "" end if,
         if p.state == "paused" then "Resume" else "Pause" end if, "P", true)
  button(c, x + 222, 365, if enabled then "end" else "" end if, "End session", "Q", false)
  stroke(c, edge, 502, 1000, 502, role_line)
  let mut heading = "ASSISTANT"
  if embedded then heading = "LOCAL ASSISTANT" end if
  if local then heading = "CONFIRM SHUTDOWN" else if not idle then heading = "ASSISTANT REQUEST" end if
  if embedded and not local and not idle and entry.submitted != "" then
    let mut request = entry.submitted
    if request.len() > 32 then request = substring(request, 0, 29) + "..." end if
    label(c, x, 547, "You asked   /   " + request, text_label, role_ink)
  else
    label(c, x, 551, heading, text_ambient, role_ink)
  end if
  if idle and embedded then
    local_input(c, p, x, entry)
    return
  end if
  if idle then
    let mut summary = "Requests off"
    let mut detail = "Only you can control this guest."
    if p.pipe == "open" then
      summary = "No pending requests"
      detail = "Each action needs your approval."
    else if p.pipe == "closed" then
      summary = "Input closed"
      detail = "You can still control this guest."
    end if
    label(c, x, 616, summary, text_reading, role_display)
    label(c, x, 690, detail, text_label, role_ink)
    if p.notice != "-" then label(c, x, 791, p.notice, text_label, role_ink) end if
  else
    label(c, x + 351, 547, p.seconds + " s", text_label, role_accent)
    let mut title = question(p.review)
    let mut effect = consequence(p.review)
    if embedded and p.review == "status" then
      title = "Check guest status?"
      effect = "Show the result here. The model receives no guest data."
    end if
    label(c, x, 600, title, text_reading, role_display)
    label(c, x, 666, effect, text_label, role_ink)
    button(c, x, 732, "allow", if local then "Discard" else "Allow once" end if, "", true)
    button(c, x + 222, 732, "deny", if local then "Cancel" else "Deny" end if, "ESC", false)
    let mut by = if local then "Operator" else "Local request pipe" end if
    if embedded and not local then by = "Local model" end if
    label(c, x, 846, by + "   /   Guest " + p.target + "   /   Gen " + p.generation, text_label, role_ink)
  end if
end fn

fn paint(output: i64, p: panel, edge: i32, dark: bool, hover: text, entry: composer) -> text
  let c = canvas { page: new_scene(1000, 1000), words: vec_new<text>(), hover: hover }
  c.page = fill(c.page, depth_surface, role_field, 0, 0, 1000, 1000)
  stroke(c, 0, 100, 1000, 100, role_line)
  stroke(c, edge, 100, edge, 914, role_line)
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
  label(c, 945, 39, "T", text_ambient, role_ink)
  guest(c, p, edge)
  controls(c, p, edge, entry)
  label(c, 43, 945, "Guest " + p.target + "   /   Generation " + p.generation, text_label, role_ink)
  label(c, edge + 43, 945, "Fission   /   Local session", text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn hit(p: panel, edge: i32, x: i32, y: i32) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  let first = x >= edge + 43 and x <= edge + 235
  let second = x >= edge + 265 and x <= edge + 457
  if p.pipe == "busy" then
    if second and y >= 732 and y <= 808 then return "deny" end if
    return ""
  end if
  if p.pipe == "local" and p.review == "none" and y >= 718 and y <= 785 then
    if x >= edge + 43 and x <= edge + 344 then return "edit" end if
    if x >= edge + 361 and x <= edge + 457 then return "submit" end if
  end if
  if p.review == "none" and y >= 365 and y <= 441 then
    if first then return operation(p) end if
    if second then return "end" end if
  else if p.review != "none" and y >= 732 and y <= 808 then
    if first then return "allow" end if
    if second then return "deny" end if
  end if
  return ""
end fn

# NIL Display v1 delivers Latin keycodes. Keep editing distinct from all
# lifecycle shortcuts. Pressing Enter can only request a proposal.
fn type_key(entry: composer, key: i64, modifiers: i64) -> text
  if key == 27 then
    entry.editing = false
    entry.draft = ""
  else if key == 13 then
    return "submit"
  else if key == 8 then
    if entry.draft.len() > 0 then
      entry.draft = substring(entry.draft, 0, (entry.draft.len() - 1) as i64)
    end if
  else if entry.draft.len() < 96 and (modifiers / 64) % 64 == 0 then
    let shift = modifiers % 4 != 0
    let mut ch = ""
    if key >= 97 and key <= 122 then
      ch = char_at("abcdefghijklmnopqrstuvwxyz", key - 97)
      if shift then ch = char_at("ABCDEFGHIJKLMNOPQRSTUVWXYZ", key - 97) end if
    else if key >= 48 and key <= 57 then
      ch = char_at("0123456789", key - 48)
      if shift and key == 49 then ch = "!" end if
    else if key == 32 then ch = " "
    else if key == 46 then ch = "."
    else if key == 44 then ch = ","
    else if key == 39 then ch = "'"
    else if key == 45 then ch = "-"
    else if key == 47 then ch = if shift then "?" else "/" end if
    end if
    entry.draft = entry.draft + ch
  end if
  return ""
end fn

fn run(session: i64, output: i64, edge: i32, path: text, once: bool) -> text
  let mut dark = false
  let mut last = ""
  let mut revision = ""
  let mut hover = ""
  let mut pressed = ""
  let mut held: i64 = 0
  let entry = composer { editing: false, draft: "", submitted: "" }
  let mut suspended = false
  let mut dirty = true
  let mut issue = set_theme(output, dark)
  if issue != "" then return issue end if
  while true
    let read = read_text(path)
    if read.is_error() then return read.unwrap_error() end if
    let raw = read.unwrap()
    let fields = split(raw, "|")
    if vec_length(fields) != 12 then return "Invalid session snapshot." end if
    let p = snapshot(fields)
    if revision != p.revision then
      pressed = ""
      hover = ""
      # A fresh observation (including a change in the separate console)
      # must never turn a letter being typed into a lifecycle shortcut.
      if p.pipe != "local" or p.review != "none" then
        entry.editing = false
        entry.draft = ""
      end if
      if p.pipe != "busy" and p.review == "none" then entry.submitted = "" end if
      revision = p.revision
    end if
    if not suspended and (dirty or raw != last) then
      issue = paint(output, p, edge, dark, hover, entry)
      if issue != "" or once then return issue end if
      if last == "" then
        writeln("ready")
        flush()
      end if
      dirty = false
      last = raw
    end if
    let event = dp_wait(session, 120)
    if event.is_error() then return event.unwrap_error() end if
    let handle = event.unwrap()
    if handle != 0 then
      let kind = dp_event_field(handle, "kind").unwrap_or(-1)
      let mut action = ""
      if kind == ND_CLOSE_REQUESTED then
        action = "end"
      else if kind == ND_SESSION_SUSPENDED or kind == ND_SESSION_RESUMED or kind == ND_OUTPUT_CHANGED then
        if kind != ND_OUTPUT_CHANGED then suspended = kind == ND_SESSION_SUSPENDED end if
        pressed = ""
        held = 0
        dirty = true
      else if not suspended and p.state != "prelaunch" then
        if kind == ND_POINTER_MOVED or kind == ND_POINTER_PRESSED or kind == ND_POINTER_RELEASED then
          let x = dp_event_field(handle, "x_thousandths").unwrap_or(-1) as i32
          let y = dp_event_field(handle, "y_thousandths").unwrap_or(-1) as i32
          let target = hit(p, edge, x, y)
          if target != hover then
            dirty = true
            hover = target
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
          else if entry.editing then
            action = type_key(entry, key, dp_event_field(handle, "modifiers").unwrap_or(0))
            dirty = true
          else if held == 0 then
            held = key
            if key == 116 then action = "theme" end if
            if key == 27 and (p.review != "none" or p.pipe == "busy") then action = "deny" end if
            if p.review == "none" and p.pipe != "busy" then
              if key == 47 and p.pipe == "local" then action = "edit" end if
              if key == 112 then action = operation(p) end if
              if key == 113 then action = "end" end if
            end if
          end if
        end if
      end if
      let released = dp_release_event(handle)
      if released.is_error() then return released.unwrap_error() end if
      if action == "edit" or action == "submit" then
        if action == "submit" and trim(entry.draft) != "" then
          writeln(revision + " ask " + entry.draft)
          flush()
          entry.submitted = entry.draft
          entry.draft = ""
          entry.editing = false
        else
          entry.editing = true
        end if
        dirty = true
      else if action == "theme" then
        dark = not dark
        issue = set_theme(output, dark)
        if issue != "" then return issue end if
        dirty = true
      else if action != "" then
        writeln(revision + " " + action)
        flush()
      end if
    end if
  end while
  return ""
end fn

fn main() -> i32
  if arg_count() < 3 or arg_count() > 4 then return 2 end if
  let source = read_text(arg(1))
  if source.is_error() then return 2 end if
  let edge = divider(source.unwrap())
  if edge <= 0 then
    write_error("Invalid Fission overview.\n")
    return 2
  end if
  let opened = dp_open_session(arg(0))
  if opened.is_error() then
    write_error(opened.unwrap_error() + "\n")
    return 1
  end if
  let session = opened.unwrap()
  let screen = dp_output_at(session, 0)
  let mut issue = ""
  match screen
    Result.Error(why) -> issue = why
    Result.Ok(output) -> issue = run(session, output, edge, arg(2), arg_count() == 4 and arg(3) == "--once")
  end match
  let closed = dp_close_session(session)
  if closed.is_error() then issue = closed.unwrap_error() end if
  if issue != "" then
    write_error(issue + "\n")
    return 1
  end if
  return 0
end fn
