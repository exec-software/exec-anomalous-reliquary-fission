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
import fission_widgets
import fission_setup
import fission_catalogue_view
import fission_history_view
import fission_library_view
import fission_hub_view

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
  saved: bool
  view: text
  captured: text
  frame_number: text
  transport: text
  report: text
end struct

fn snapshot(parts: vec<text>) -> panel
  return panel {
    revision: vec_get(parts, 0).unwrap(), profile: vec_get(parts, 1).unwrap(),
    memory: vec_get(parts, 2).unwrap(), cpus: vec_get(parts, 3).unwrap(),
    engine: vec_get(parts, 4).unwrap(), state: vec_get(parts, 5).unwrap(),
    review: vec_get(parts, 6).unwrap(), seconds: vec_get(parts, 7).unwrap(),
    notice: vec_get(parts, 8).unwrap(), pipe: vec_get(parts, 9).unwrap(),
    target: vec_get(parts, 10).unwrap(), generation: vec_get(parts, 11).unwrap(),
    saved: vec_get(parts, 12).unwrap() == "saved", view: vec_get(parts, 13).unwrap(),
    captured: vec_get(parts, 14).unwrap(), frame_number: vec_get(parts, 15).unwrap(),
    transport: vec_get(parts, 16).unwrap_or("-"), report: vec_get(parts, 17).unwrap_or("-")
  }
end fn

struct composer
  editing: bool
  draft: text
  submitted: text
end struct

fn row(c: canvas, edge: i32, y: i32, name: text, value: text)
  stroke(c, 43, y, edge - 43, y, role_line)
  label(c, 43, y + 23, name, text_label, role_ink)
  label(c, 247, y + 23, value, text_label, role_display)
end fn

fn report_label(report: text) -> text
  if report == "-" then return "None received" end if
  if report == "boot" then return "Boot ready" end if
  if report == "shell" then return "Shell ready" end if
  if report == "desktop" then return "Desktop ready" end if
  if report == "workspace" then return "Workspace frame" end if
  if report == "halted" then return "Kernel halted" end if
  return ""
end fn

fn guest(c: canvas, p: panel, edge: i32, can_view: bool)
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
  if p.saved then name = "Saved VM" end if
  label(c, 247, 270, name, text_reading, role_display)
  label(c, 247, 333, disk + "   /   x86-64", text_label, role_ink)
  c.page = ring(c.page, depth_surface, role_accent, 252, 405, 7, false)
  c.page = fill(c.page, depth_surface, role_accent, 250, 402, 4, 6)
  let mut state = if live then "VM running" else "VM paused" end if
  if p.state == "prelaunch" then state = "VM starting" end if
  label(c, 267, 392, state, text_label, role_ink)
  if can_view then button(c, 247, 449, "preview", "View screen", "V", false) end if
  stroke(c, 43, 545, edge - 43, 545, role_line)
  label(c, 43, 565, "Guest report", text_label, role_ink)
  label(c, 247, 565, report_label(p.report), text_label,
        if p.report == "halted" then role_accent else role_display end if)
  row(c, edge, 602, "Processors", p.cpus + if p.cpus == "1" then " vCPU" else " vCPUs" end if)
  row(c, edge, 659, "Memory", p.memory + " MiB")
  row(c, edge, 716, "Acceleration", if p.engine == "kvm" then "KVM" else "TCG" end if)
  row(c, edge, 773, "Network", "Disconnected")
  let mode = if p.profile == "iso" then "Read only" else "Temporary overlay" end if
  row(c, edge, 830, "Storage", if p.saved then "Persistent disk" else mode end if)
end fn

fn operation(p: panel) -> text
  if p.state == "running" then return "pause" end if
  return "resume"
end fn

fn question(action: text) -> text
  let key = reviewed_key(action)
  if key != "" then return "Send " + key + " to guest?" end if
  if action == "pause" then return "Pause this guest?" end if
  if action == "resume" then return "Resume this guest?" end if
  if action == "status" then return "Share guest status?" end if
  return "End this session?"
end fn

fn consequence(action: text) -> text
  if action == "key-enter" then return "Enter may confirm a destructive action." end if
  if action == "key-esc" then return "Esc may dismiss a dialog or cancel an action." end if
  if reviewed_key(action) != "" then return "Send one arrow key to the running guest." end if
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
  let local = p.review == "end" or p.review == "force"
  label(c, x, 154, "SESSION CONTROLS", text_ambient, role_ink)
  label(c, x, 222, "Virtual machine", text_reading, role_display)
  let note = if p.saved then "Changes are written to this machine's disk." else "Ending this session discards all guest changes." end if
  label(c, x, 294, note, text_label, role_ink)
  button(c, x, 365, if enabled then operation(p) else "" end if,
         if p.state == "paused" then "Resume" else "Pause" end if, "P", true)
  button(c, x + 222, 365, if enabled then "end" else "" end if, if p.saved then "Power" else "End session" end if, "Q", false)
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
    else if p.pipe == "withdrawn" then
      summary = "Assistant disconnected"
      detail = "The reviewed catalogue is no longer current."
    else if p.pipe == "closed" then
      summary = "Input closed"
      detail = "You can still control this guest."
    end if
    label(c, x, 616, summary, text_reading, role_display)
    label(c, x, 690, detail, text_label, role_ink)
    let mut note = p.notice
    if p.pipe == "withdrawn" and (entry.editing or note == "-") then
      note = "Manual controls remain available."
      if entry.editing then note = "Draft cleared. Press Esc for keyboard controls." end if
    end if
    if note != "-" then label(c, x, 791, note, text_label, role_ink) end if
  else
    label(c, x + 351, 547, p.seconds + " s", text_label, role_accent)
    let mut title = question(p.review)
    let mut effect = consequence(p.review)
    let mut confirm = if local then "Discard" else "Allow once" end if
    if p.saved and p.review == "force" then
      title = "Force power off?"
      effect = "Unsaved work may be lost and the disk may be damaged."
      confirm = "Force off"
    else if p.saved and (p.review == "end" or p.review == "shutdown") then
      title = "Request shutdown?"
      effect = "Send the power button signal. The guest may ignore it."
      if local then confirm = "Shut down" end if
    end if
    if embedded and p.review == "status" then
      title = "Check guest status?"
      effect = "Show the result here. The model receives no guest data."
    end if
    label(c, x, 600, title, text_reading, role_display)
    label(c, x, 666, effect, text_label, role_ink)
    button(c, x, 732, "allow", confirm, "", true)
    button(c, x + 222, 732, "deny", if local then "Cancel" else "Deny" end if, "ESC", false)
    let mut by = if local then "Operator" else "Local request pipe" end if
    if embedded and not local then by = "Local model" end if
    if p.saved and p.review == "end" then
      label(c, x, 846, "Force power off instead    F", text_label,
            if c.hover == "force" then role_display else role_accent end if)
    else
      label(c, x, 846, by + "   /   Guest " + p.target + "   /   Gen " + p.generation, text_label, role_ink)
    end if
  end if
end fn

fn watch_action(p: panel) -> text
  if p.view == "watch" then return "freeze" end if
  if p.view == "preview" and p.state == "running" then return "watch" end if
  return ""
end fn

fn streaming(p: panel) -> bool
  return p.view == "live" or p.view == "pull"
end fn

fn pointer_view(p: panel) -> bool
  return p.view == "trackpad" or streaming(p) or p.view == "drag"
end fn

fn typing_view(p: panel) -> bool
  return p.view == "typing" or p.view == "physical" or p.view == "altgr" or p.view == "compose"
end fn

fn layout_switch(target: text) -> bool
  return target == "physical" or target == "altgr" or target == "plain" or target == "compose" or target == "standard"
end fn

fn automatic(p: panel) -> bool
  return p.view == "watch" or p.view == "keys" or typing_view(p) or pointer_view(p)
end fn

struct keyboard
  available: bool
  physical: bool
  commits: bool
  awaiting_text: bool
  selected: text
  sequence: i64
  right_alt: bool
end struct

# A stroke is a relative displacement, never a location on the scaled guest.
# Only the local window sees absolute positions. Live movement spends at
# most one relative sample per displayed frame, across all strokes.
struct trackpad
  available: bool
  wheel: bool
  active: bool
  selected: text
  dragging: bool
  carrying: bool
  buttons: i32
  start_x: i32
  start_y: i32
  x: i32
  y: i32
  sent_x: i64
  sent_y: i64
  source: text
  spent: text
end struct

fn pad_target(target: text) -> bool
  return target == "trackpad" or target == "live" or target == "drag" or target == "pull" or target == "move" or
         target == "click left" or target == "click right" or target == "scroll up" or target == "scroll down"
end fn

fn fresh_pointer(output: i64, handle: i64) -> bool
  let age = dp_event_field(handle, "pointer_age_ms").unwrap_or(-1)
  return age >= 0 and age < 500 and dp_output_field(output, "keyboard_focus").unwrap_or(0) == 1
end fn

# Each accepted wheel event requests a single step on the displayed
# revision. Never accumulate momentum for a later frame.
fn wheel_step(output: i64, handle: i64, frame: text) -> text
  let mods = dp_event_field(handle, "modifiers").unwrap_or(-1)
  if mods < 0 or mods % 4 != 0 or (mods / 64) % 64 != 0 or (mods / 16384) % 2 != 0 then return "" end if
  if dp_event_field(handle, "scroll_x").unwrap_or(1) != 0 or not fresh_pointer(output, handle) then return "" end if
  let dy = dp_event_field(handle, "scroll_y").unwrap_or(0)
  if dy > 0 then return "scroll up " + frame end if
  if dy < 0 then return "scroll down " + frame end if
  return ""
end fn

# Scale both axes by the same physical distance. At most half the
# normalized stroke fits comfortably in one PS/2 update. Round to nearest.
fn pad_delta(distance: i32, extent: i64, longest: i64) -> i64
  let amount = (distance as i64) * extent
  if amount < 0 then return -((longest - amount) / (longest * 2)) end if
  return (amount + longest) / (longest * 2)
end fn

fn pad_motion(pad: trackpad, output: i64, x: i32, y: i32, p: panel) -> text
  let width = dp_output_field(output, "width").unwrap_or(0)
  let height = dp_output_field(output, "height").unwrap_or(0)
  if width <= 0 or height <= 0 then return "" end if
  let live = streaming(p)
  # A drag also needs a press and release in the guest's PS/2 queue.
  # Halve normal sensitivity so motion fits in at most two packets.
  let extent = if width > height then width else height end if
  let longest = if p.view == "drag" or p.view == "pull" then extent * 2 else extent end if
  # Round once from the stroke origin so slow movements and changes
  # of direction do not lose fractions on every sample.
  let mut dx = pad_delta(x - pad.start_x, width, longest)
  let mut dy = pad_delta(y - pad.start_y, height, longest)
  if live then
    # Use the same grid on both sides of the origin. Rounding two
    # opposite half steps outwards could exceed the pad by one count.
    dx = pad_delta(x, width, longest) - pad_delta(pad.start_x, width, longest) - pad.sent_x
    dy = pad_delta(y, height, longest) - pad_delta(pad.start_y, height, longest) - pad.sent_y
  end if
  if dx == 0 and dy == 0 then return "" end if
  let delta = Convert.i64_to_text(dx) + " " + Convert.i64_to_text(dy)
  if live then
    pad.sent_x = pad.sent_x + dx
    pad.sent_y = pad.sent_y + dy
    pad.spent = p.frame_number
    let verb = if p.view == "pull" then "carry " else "slide " end if
    pad.carrying = p.view == "pull"
    return verb + delta + " " + pad.source + " " + p.frame_number
  end if
  if p.view == "drag" then return "drop " + delta + " " + p.frame_number end if
  return "move " + delta + " " + p.frame_number
end fn

fn release_pad(pad: trackpad, output: i64, target: text, x: i32, y: i32, p: panel) -> text
  if target == "trackpad" then
    pad.active = true
    pad.selected = ""
    return "trackpad"
  end if
  if not pad.active then return "" end if
  if target == "live" or target == "drag" or target == "pull" then
    pad.selected = target
    return target
  end if
  if streaming(p) then return "" end if
  if target != "move" then return target + " " + p.frame_number end if
  if not pad.dragging then return "" end if
  if p.view == "drag" and pad.selected != "drag" then return "" end if
  let message = pad_motion(pad, output, x, y, p)
  if p.view == "drag" and message != "" then pad.selected = "" end if
  return message
end fn

fn guest_key(index: i32) -> text
  if index == 0 then return "up" end if
  if index == 1 then return "down" end if
  if index == 2 then return "left" end if
  if index == 3 then return "right" end if
  if index == 4 then return "esc" end if
  return "enter"
end fn

fn key_row(c: canvas, enabled: bool)
  let mut slot: i32 = 0
  for name in ["Up", "Down", "Left", "Right", "Esc", "Enter"]
    let left = 46 + slot * 80
    let active = enabled and c.hover == "tap " + guest_key(slot)
    let border = if active then role_accent else role_line end if
    let ink = if enabled then role_display else role_ink_dim end if
    stroke(c, left, 808, left + 68, 808, border)
    stroke(c, left, 884, left + 68, 884, border)
    stroke(c, left, 808, left, 884, border)
    stroke(c, left + 68, 808, left + 68, 884, border)
    label(c, left + 34 - (name.len() as i32) * 3, 833, name, text_label, ink)
    slot = slot + 1
  end for
end fn

fn show_screen(output: i64, p: panel, dark: bool, hover: text, image: i32, keys: keyboard, blocked: bool,
               pad: trackpad) -> text
  let typing = typing_view(p)
  let live = p.view == "live"
  let drop = p.view == "drag"
  let pull = p.view == "pull"
  let pointing = pointer_view(p)
  let c = desk_chrome(0, dark, hover, not typing and not blocked)
  let watching = automatic(p)
  let mut watch_label = "Auto refresh on"
  if p.transport == "ready" then watch_label = "Starting stream" end if
  if p.transport == "stream" then watch_label = "Streaming locally" end if
  if p.transport == "fallback" then watch_label = "Using stills" end if
  if typing then
    c.page = ring(c.page, depth_surface, role_accent, 428, 50, 7, true)
    let mut mode = if p.view == "typing" then "TYPING IN GUEST" else "PHYSICAL KEYS" end if
    if p.view == "compose" then mode = "US INTERNATIONAL" end if
    label(c, 446, 37, if p.notice == "pending" then "WAITING FOR FRAME" else mode end if,
          text_ambient, role_accent)
    if (p.view == "physical" or p.view == "altgr") and p.notice == "-" then
      label(c, 575, 37, if p.view == "altgr" then "AltGr enabled" else "Sending key positions" end if,
            text_label, role_display)
    end if
  else if pointing then
    c.page = ring(c.page, depth_surface, role_accent, 428, 50, 7, true)
    let mut mode = if live then "LIVE MOVE" else "TRACKPAD" end if
    if drop then mode = "DRAG ONCE" end if
    if pull then mode = "LIVE DRAG" end if
    label(c, 446, 37, mode, text_ambient, role_accent)
    let mut status = if p.notice == "pending" then "Waiting for frame" else p.notice end if
    if pad.dragging then
      status = if live then "Release to stop" else "Release to move" end if
      if drop or pull then status = "Release to drop" end if
    end if
    if status == "-" then status = "Ready" end if
    label(c, 575, 37, status, text_label, role_display)
  else if p.view == "keys" then
    label(c, 434, 37, "GUEST KEYS", text_ambient, role_accent)
    let status = if p.notice == "pending" then "Waiting for frame" else p.notice end if
    if status != "-" then label(c, 551, 37, status, text_label, role_display) end if
  else
    label(c, 434, 37, "GUEST SCREEN", text_ambient, role_ink)
    if p.view == "watch" and keys.available then label(c, 575, 37, watch_label, text_label, role_display) end if
  end if
  c.page = corner_marks(c.page, depth_surface, if typing or pointing then role_accent else role_line end if, 35, 118, 930, 664, 12)
  if image > 0 then
    c.page = content(c.page, depth_surface, 43, 128, 914, 644, image)
    if pointing and pad.dragging then
      stroke(c, pad.start_x, pad.start_y, pad.x, pad.y, role_accent)
      c.page = ring(c.page, depth_surface, role_accent, pad.start_x, pad.start_y, 6, false)
      c.page = ring(c.page, depth_surface, role_accent, pad.x, pad.y, 6, true)
    end if
  else
    label(c, 373, 417, "Screen unavailable", text_reading, role_display)
    label(c, 373, 485, "Refresh or return to the controls.", text_label, role_ink)
  end if
  let prefix = if p.transport == "stream" then "Stream " else if watching then "Frame " else "Still " end if end if
  let caption = if image > 0 then prefix + p.frame_number + "   /   " + p.captured else "No image" end if
  let state = if p.state == "paused" then "Guest paused" else "Guest running" end if
  if typing then
    let ready = image > 0 and p.notice == "-"
    if p.view == "typing" then
      label(c, 43, 829, if ready then "Connected" else "Waiting" end if, text_reading, role_display)
      if keys.commits then
        sized_button(c, 213, 808, 124, if ready then "compose" else "" end if, "US Intl", "", false)
      end if
      if keys.physical then
        sized_button(c, 347, 808, 166, if ready then "physical" else "" end if, "Physical keys", "", false)
      end if
    else if p.view == "compose" then
      label(c, 43, 829, if ready then "Accented text" else "Waiting" end if, text_reading, role_display)
      sized_button(c, 347, 808, 166, if ready then "standard" else "" end if, "Standard keys", "", false)
    else
      let enabled = p.view == "altgr"
      let target = if enabled then "plain" else "altgr" end if
      label(c, 43, 829, if ready then "Guest layout" else "Waiting" end if, text_reading, role_display)
      sized_button(c, 213, 808, 124, if ready then target else "" end if,
                   if enabled then "Disable AltGr" else "Enable AltGr" end if, "", false)
    end if
    button(c, 543, 808, "done", "Stop typing", "ESC", true)
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    let mut hint = "Esc or switching windows releases the keyboard."
    if keys.physical then hint = "Choose Physical keys to use the guest layout." end if
    if keys.commits then hint = "US Intl requires a US International guest layout." end if
    if p.view == "compose" then hint = "Use Standard keys for Enter and navigation." end if
    if p.view == "physical" then hint = "Enable AltGr if the guest uses Right Alt for text." end if
    if p.view == "altgr" then hint = "Hold Right Alt while typing. Esc stops typing." end if
    label(c, 543, 945, hint, text_label, role_ink)
  else if live or drop or pull then
    label(c, 43, 833, if live then "Movement only" else "Left button" end if, text_reading, role_display)
    sized_button(c, 230, 808, 166, "trackpad", if drop then "Cancel drag" else "Switch to trackpad" end if, "", false)
    sized_button(c, 543, 808, 105, "done", "Done", "ESC", true)
    if drop then
      let ready = image > 0 and p.notice != "pending"
      sized_button(c, 660, 808, 91, if ready then "pull" else "" end if, "Live drag", "", false)
    end if
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    let hint = if pull then "Hold and move to drag. Release to drop. Limit 15 s." else
               if drop then "Draw a stroke. Release to drag from the guest cursor." else
               "Drag to move. Switch to trackpad to click or scroll." end if end if
    label(c, 543, 945, hint, text_label, role_ink)
  else if pointing then
    let ready = image > 0 and p.notice != "pending"
    # No guest action overlaps the button that opens the trackpad.
    sized_button(c, 43, 808, 84, if ready then "click left" else "" end if, "Left click", "", false)
    sized_button(c, 139, 808, 84, if ready then "click right" else "" end if, "Right click", "", false)
    label(c, 278, 833, "Scroll one step", text_label, role_display)
    sized_button(c, 404, 808, 55, if ready then "scroll up" else "" end if, "Up", "", false)
    sized_button(c, 468, 808, 57, if ready then "scroll down" else "" end if, "Down", "", false)
    sized_button(c, 543, 808, 105, "done", "Done", "ESC", true)
    sized_button(c, 660, 808, 91, if ready then "live" else "" end if, "Live move", "", false)
    sized_button(c, 763, 808, 94, if ready then "drag" else "" end if, "Drag once", "", false)
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    let hint = if pad.wheel then "Drag to move. Use the wheel over the screen to scroll." else
               "Drag to move. Use Up or Down to scroll." end if
    label(c, 543, 945, hint, text_label, role_ink)
  else if p.view == "watch" and keys.available and image > 0 then
    if not pad.available then button(c, 43, 808, "typing", "Type in guest", "", false) end if
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    if blocked then
      label(c, 543, 945, "Typing stopped. Click or press Esc for shortcuts.", text_label, role_accent)
    else if p.notice == "typing-stopped" then
      label(c, 543, 945, "Typing stopped. Check the guest before continuing.", text_label, role_accent)
    else if p.transport == "tablet" then
      label(c, 543, 945, "Use the mouse in the separate window.", text_label, role_ink)
    else
      label(c, 543, 945, "No input is sent to the guest.", text_label, role_ink)
    end if
  else if p.view == "keys" then
    key_row(c, image > 0 and p.notice != "pending")
    button(c, 543, 808, "done", "Done", "K", true)
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    label(c, 543, 945, "Click to send one key. Your keyboard stays local.", text_label, role_ink)
  else
    label(c, 43, 833, caption + "   /   " + if watching then watch_label else state end if,
          text_label, role_display)
    label(c, 43, 945, "Guest " + p.target + "   /   Generation " + p.generation, text_label, role_ink)
    label(c, 543, 945, if blocked then "Click or press Esc for shortcuts." else "No input is sent to the guest." end if,
          text_label, role_ink)
  end if
  if p.view == "watch" and pad.available and image > 0 then
    sized_button(c, 43, 808, 166, "typing", "Type in guest", "", false)
    if p.transport == "tablet" then
      label(c, 246, 833, "USB tablet", text_label, role_ink)
    else
      sized_button(c, 230, 808, 166, "trackpad", "Trackpad", "", false)
    end if
    sized_button(c, 417, 808, 166, "freeze", "Freeze", if blocked then "" else "A" end if, true)
    sized_button(c, 604, 808, 166, "keys", "Guest keys", if blocked then "" else "K" end if, false)
    sized_button(c, 791, 808, 166, "back", "Back", "ESC", false)
    return present_desk(output, c.page, c.words)
  else if p.view == "watch" then
    button(c, 321, 808, "freeze", "Freeze", if blocked then "" else "A" end if, true)
    if image > 0 then button(c, 543, 808, "keys", "Guest keys", if blocked then "" else "K" end if, false) end if
  else if p.view != "keys" and not typing and not pointing then
    if image > 0 and watch_action(p) != "" then
      button(c, 321, 808, "watch", if p.transport == "ready" then "Start stream" else "Auto refresh" end if, "A", false)
    end if
    button(c, 543, 808, "refresh", "Refresh", "R", true)
  end if
  if pointing then
    sized_button(c, 869, 808, 88, "back", "Back", "", false)
  else
    button(c, 765, 808, "back", "Back", if typing then "" else "ESC" end if, false)
  end if
  return present_desk(output, c.page, c.words)
end fn

fn paint(output: i64, p: panel, edge: i32, dark: bool, hover: text, entry: composer, can_view: bool, blocked: bool) -> text
  let c = desk_chrome(edge, dark, hover, not blocked)
  guest(c, p, edge, can_view)
  controls(c, p, edge, entry)
  label(c, 43, 945, "Guest " + p.target + "   /   Generation " + p.generation, text_label, role_ink)
  label(c, edge + 43, 945, if blocked then "Typing stopped. Click or press Esc for shortcuts."
        else "Fission   /   Local session" end if, text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn hit(p: panel, edge: i32, x: i32, y: i32, can_view: bool, image: i32, keys: keyboard, pad: trackpad) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  if p.view != "desk" then
    # A repaint can encounter a retired slot just before the next panel
    # arrives. Keep tracking an existing stroke across that gap, but never
    # start one or dispatch without an image. Losing the current frame
    # makes the host retire the mode and its control revision.
    let tracking = streaming(p) and pad.dragging
    if pointer_view(p) and pad.active and (image > 0 or tracking) and p.notice != "pending" and
       x >= 43 and x <= 957 and y >= 128 and y <= 772 then return "move" end if
    if y >= 808 and y <= 884 then
      if p.view == "watch" and pad.available and image > 0 then
        if x >= 43 and x <= 209 then return "typing" end if
        if x >= 230 and x <= 396 and p.transport != "tablet" then return "trackpad" end if
        if x >= 417 and x <= 583 then return "freeze" end if
        if x >= 604 and x <= 770 then return "keys" end if
        if x >= 791 and x <= 957 then return "back" end if
        return ""
      end if
      if pointer_view(p) then
        if x >= 869 and x <= 957 then return "back" end if
        if x >= 543 and x <= 648 then return "done" end if
        if streaming(p) or p.view == "drag" then
          if x >= 230 and x <= 396 then return "trackpad" end if
          if p.view == "drag" and pad.selected == "drag" and image > 0 and p.notice != "pending" and
             x >= 660 and x <= 751 then return "pull" end if
          return ""
        end if
        if pad.active and image > 0 and p.notice != "pending" then
          if x >= 660 and x <= 751 then return "live" end if
          if x >= 763 and x <= 857 then return "drag" end if
          if x >= 43 and x <= 127 then return "click left" end if
          if x >= 139 and x <= 223 then return "click right" end if
          if x >= 404 and x <= 459 then return "scroll up" end if
          if x >= 468 and x <= 525 then return "scroll down" end if
        end if
        return ""
      end if
      if x >= 765 and x <= 957 then return "back" end if
      if typing_view(p) then
        if x >= 543 and x <= 735 then return "done" end if
        if keys.selected == p.view and image > 0 and p.notice == "-" then
          if p.view == "typing" then
            if keys.commits and x >= 213 and x <= 337 then return "compose" end if
            if keys.physical and x >= 347 and x <= 513 then return "physical" end if
          else if p.view == "compose" then
            if x >= 347 and x <= 513 then return "standard" end if
          else if keys.physical and x >= 213 and x <= 337 then
            return if p.view == "altgr" then "plain" else "altgr" end if
          end if
        end if
        return ""
      end if
      if p.view == "watch" and keys.available and image > 0 and x >= 43 and x <= 235 then return "typing" end if
      if p.view == "keys" then
        if x >= 543 and x <= 735 then return "done" end if
        if image > 0 and p.notice != "pending" and x >= 46 and x <= 514 then
          let slot = (x - 46) / 80
          if x <= 114 + slot * 80 then return "tap " + guest_key(slot) end if
        end if
        return ""
      end if
      if x >= 321 and x <= 513 and image > 0 then return watch_action(p) end if
      if x >= 543 and x <= 735 then
        if p.view != "watch" then return "refresh" end if
        if image > 0 then return "keys" end if
      end if
    end if
    return ""
  end if
  if can_view and x >= 247 and x <= 439 and y >= 449 and y <= 525 then return "preview" end if
  let first = x >= edge + 43 and x <= edge + 235
  let second = x >= edge + 265 and x <= edge + 457
  if p.saved and p.review == "end" and first and y >= 829 and y <= 890 then return "force" end if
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

# Right Alt is local state only. The guest receives complete chords.
fn altgr_position(value: i64) -> bool
  return (value >= 4 and value <= 39) or (value >= 45 and value <= 56) or value == 100
end fn

# Only a physical click starts typing. Ignore repeats and host chords,
# then let the host's fixed key table validate each numbered press.
fn guest_press(output: i64, handle: i64, key: i64, p: panel, image: i32, keys: keyboard, switching: bool) -> text
  if key == 27 then return "done" end if
  let mods = dp_event_field(handle, "modifiers").unwrap_or(-1)
  let age = dp_event_field(handle, "key_age_ms").unwrap_or(-1)
  let physical = p.view == "physical" or p.view == "altgr"
  let value = if physical then dp_event_field(handle, "key_position").unwrap_or(-1) else key end if
  if physical and value == 41 then return "done" end if
  # SDL modifier bits 6–11 cover Ctrl, Alt and GUI. Only right Alt
  # (bit 9) on its own may select the third level. Shift is separate.
  let chord = (mods / 64) % 64
  let right = p.view == "altgr" and chord == 8 and (mods / 16384) % 2 == 0
  if physical and value == 230 then
    keys.right_alt = false
    if not right then return "" end if
    if switching or keys.selected != p.view or p.notice != "-" or image <= 0 or age < 0 or age >= 500 or
       dp_event_field(handle, "key_repeat").unwrap_or(-1) != 0 or
       dp_output_field(output, "keyboard_focus").unwrap_or(0) != 1 then return "missed" end if
    keys.right_alt = true
    return ""
  end if
  if key >= 1073742048 and key <= 1073742055 then return "" end if
  if physical and value >= 224 and value <= 231 then return "" end if
  if (mods / 16384) % 2 != 0 or (chord != 0 and not right) then return "" end if
  if right and not keys.right_alt then return "" end if
  # Missing position data must stop the word before a trailing Enter.
  if right and value > 0 and not altgr_position(value) then return "" end if
  # A letter during a held layout click has no unambiguous mapping.
  if switching or mods < 0 or dp_event_field(handle, "key_repeat").unwrap_or(-1) != 0 or age < 0 or age >= 500 or image <= 0 or
     p.view != keys.selected or p.notice != "-" or dp_output_field(output, "keyboard_focus").unwrap_or(0) != 1 then
    return "missed"
  end if
  if p.view == "compose" then
    # Only let the immediately following text commit consume this press.
    # Hosts may report a dead key without a usable logical keycode.
    keys.awaiting_text = key == 0 or (key >= 32 and key != 127)
    return ""
  end if
  if value <= 0 then return "missed" end if
  let shift = if mods % 4 != 0 then "1" else "0" end if
  let mut verb = if physical then "position " else "press " end if
  if right then verb = "level3 " end if
  keys.sequence = keys.sequence + 1
  return verb + Convert.i64_to_text(keys.sequence) + " " + p.frame_number + " " + Convert.i64_to_text(value) + " " + shift
end fn

fn guest_text(output: i64, handle: i64, p: panel, image: i32, keys: keyboard) -> text
  if not keys.awaiting_text then return "" end if
  keys.awaiting_text = false
  let age = dp_event_field(handle, "text_age_ms").unwrap_or(-1)
  if p.view != "compose" or keys.selected != p.view or p.notice != "-" or image <= 0 or
     age < 0 or age >= 500 or dp_output_field(output, "keyboard_focus").unwrap_or(0) != 1 or
     dp_event_field(handle, "text_length").unwrap_or(0) != 1 then return "missed" end if
  let scalar = dp_event_field(handle, "text_scalar").unwrap_or(-1)
  if scalar < 32 or scalar > 1114111 then return "missed" end if
  keys.sequence = keys.sequence + 1
  return "glyph " + Convert.i64_to_text(keys.sequence) + " " + p.frame_number + " " + Convert.i64_to_text(scalar)
end fn

fn run(session: i64, output: i64, edge: i32, path: text, once: bool, initial_dark: bool) -> text
  let mut dark = initial_dark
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
  let supported = dp_output_field(output, "preview_available").unwrap_or(0) == 1
  # Reading this optional field subscribes to individual focus transitions.
  let can_type = supported and dp_output_field(output, "keyboard_focus").unwrap_or(-1) >= 0
  let pad = trackpad {
    available: can_type and dp_output_field(output, "pointer_timing").unwrap_or(0) == 1,
    wheel: dp_output_field(output, "pointer_modifiers").unwrap_or(0) == 1,
    active: false, selected: "", dragging: false, carrying: false, buttons: 0, start_x: 0, start_y: 0, x: 0, y: 0,
    sent_x: 0, sent_y: 0, source: "", spent: ""
  }
  let keys = keyboard {
    available: can_type, selected: "", sequence: 0, right_alt: false,
    commits: pad.available and dp_output_field(output, "text_commits").unwrap_or(0) == 1 and
             dp_output_field(output, "reset_text_input").unwrap_or(0) == 1,
    awaiting_text: false,
    physical: pad.available and dp_output_field(output, "physical_keys").unwrap_or(0) == 1
  }
  let mut block_shortcuts = false
  let mut image: i32 = 0
  let mut loaded = ""
  let mut reported = ""
  while true
    let read = read_text(path)
    if read.is_error() then return read.unwrap_error() end if
    let raw = read.unwrap()
    let fields = split(raw, "|")
    if vec_length(fields) < 16 or vec_length(fields) > 18 then return "Invalid session snapshot." end if
    let storage = vec_get(fields, 12).unwrap()
    if storage != "saved" and storage != "temporary" then return "Invalid storage mode." end if
    let p = snapshot(fields)
    if report_label(p.report) == "" then return "Invalid guest report." end if
    if p.transport != "-" and p.transport != "ready" and p.transport != "stream" and
       p.transport != "fallback" and p.transport != "tablet" then
      return "Invalid guest display."
    end if
    if p.view != "desk" and p.view != "preview" and p.view != "unavailable" and not automatic(p) then
      return "Invalid guest view."
    end if
    if revision != p.revision then
      pressed = ""
      hover = ""
      keys.right_alt = false
      keys.awaiting_text = false
      pad.dragging = false
      pad.carrying = false
      if not pointer_view(p) then pad.active = false end if
      if not streaming(p) and p.view != "drag" then pad.selected = "" end if
      # A Watch click and suspension can cross in the two private pipes.
      if suspended and automatic(p) then
        writeln(p.revision + " back")
        flush()
      else if (typing_view(p) and keys.selected != p.view) or (p.view == "trackpad" and not pad.active) or
              ((streaming(p) or p.view == "drag") and not (pad.active and pad.selected == p.view)) then
        writeln(p.revision + " done")
        flush()
      else if keys.selected != "" and not typing_view(p) then
        # A pause or a missed key can cut a word in half. Keep its
        # remaining letters out of the desk's power and review shortcuts.
        keys.selected = ""
        block_shortcuts = true
      end if
      # A fresh observation (including a change in the separate console)
      # must never turn a letter being typed into a lifecycle shortcut.
      if p.pipe != "local" or p.review != "none" then
        # Dropping a registration can interrupt a word. Discard the text
        # but keep swallowing keystrokes until the operator leaves editing.
        entry.editing = entry.editing and p.pipe == "withdrawn" and p.review == "none"
        entry.draft = ""
      end if
      if p.pipe != "busy" and p.review == "none" then entry.submitted = "" end if
      revision = p.revision
    end if
    let can_view = supported and p.review == "none" and p.pipe != "busy" and not entry.editing and
                   (p.state == "running" or p.state == "paused")
    # A replacement frame is not a change of controls. Keep pointer and
    # keyboard state intact across automatic image publications.
    if p.view != "preview" and not automatic(p) and loaded != "" then
      let _ = dp_output_field(output, "preview_image")
      loaded = ""
      image = 0
    end if
    if not suspended and (dirty or raw != last) then
      if p.view == "desk" then
        issue = paint(output, p, edge, dark, hover, entry, can_view, block_shortcuts)
      else
        if supported and (p.view == "preview" or automatic(p)) and loaded != p.frame_number then
          image = dp_output_field(output, "preview_image").unwrap_or(0) as i32
          loaded = p.frame_number
        end if
        issue = show_screen(output, p, dark, hover, image, keys, block_shortcuts, pad)
        if issue != "" and image > 0 then
          # A replacement can retire the handle between input and submit.
          image = 0
          issue = show_screen(output, p, dark, hover, image, keys, block_shortcuts, pad)
        end if
      end if
      if issue != "" or once then return issue end if
      if last == "" then
        writeln("ready")
        flush()
      else if automatic(p) then
        # A hover, resize or theme change can discover a revoked slot
        # after this frame was shown. Report that change exactly once.
        let result = if image > 0 then " shown " else " missing " end if
        let reply = revision + result + p.frame_number
        if reply != reported then
          writeln(reply)
          flush()
          reported = reply
        end if
      end if
      dirty = false
      last = raw
    end if
    # Drain live motion bursts before sending the latest position. Every
    # event still participates in cancellation if it leaves the pad or is stale.
    let sample = streaming(p) and pad.selected == p.view and pad.dragging and pad.buttons == 1 and pressed == "move" and
                 pad.source != "" and pad.spent != p.frame_number and image > 0 and not suspended
    let interval = if p.transport == "stream" then 12 else if automatic(p) then 40 else 120 end if end if
    let event = dp_wait(session, if sample then 0 else interval end if)
    if event.is_error() then return event.unwrap_error() end if
    let handle = event.unwrap()
    if handle == 0 then keys.awaiting_text = false end if
    # Drain queued releases and interruptions first. Never flush leftover
    # motion from a released stroke. Keep only the most recent position.
    if handle == 0 and sample then
      if dp_output_field(output, "keyboard_focus").unwrap_or(0) == 1 then
        let message = pad_motion(pad, output, pad.x, pad.y, p)
        if message != "" then
          writeln(revision + " " + message)
          flush()
        end if
      else
        pad.dragging = false
        if p.view == "pull" then
          pad.selected = ""
          pad.carrying = false
          pad.active = false
          writeln(revision + " done")
          flush()
        end if
        pressed = ""
        dirty = true
      end if
      pad.source = ""
    end if
    if handle != 0 then
      let kind = dp_event_field(handle, "kind").unwrap_or(-1)
      if kind != ND_TEXT_COMMITTED then keys.awaiting_text = false end if
      let mut action = ""
      if kind == ND_CLOSE_REQUESTED then
        action = if p.view == "desk" then "end" else "back" end if
      else if kind == ND_SESSION_SUSPENDED or kind == ND_SESSION_RESUMED or kind == ND_OUTPUT_CHANGED then
        if kind != ND_OUTPUT_CHANGED then suspended = kind == ND_SESSION_SUSPENDED end if
        let focus = dp_event_field(handle, "keyboard_focus").unwrap_or(-1)
        if suspended or focus == 0 then pad.buttons = 0 end if
        if suspended and automatic(p) then
          action = "back"
          if keys.selected != "" then block_shortcuts = true end if
        else if (keys.selected != "" or pad.active) and focus == 0 then
          action = "done"
          if keys.selected != "" then block_shortcuts = true end if
        end if
        pad.dragging = false
        pressed = ""
        held = 0
        dirty = true
      else if not suspended and p.state != "prelaunch" then
        if kind == ND_POINTER_SCROLLED then
          # Use the position attached to this event, never the last hover.
          # A wheel during a held gesture cancels both actions.
          if pad_target(pressed) or layout_switch(pressed) or (pad.active and pressed != "") then
            pressed = ""
            pad.dragging = false
            dirty = true
          else if p.view == "trackpad" and pad.active and pad.wheel and pad.buttons == 0 then
            let x = dp_event_field(handle, "x_thousandths").unwrap_or(-1) as i32
            let y = dp_event_field(handle, "y_thousandths").unwrap_or(-1) as i32
            if hit(p, edge, x, y, can_view, image, keys, pad) == "move" then
              action = wheel_step(output, handle, p.frame_number)
            end if
          end if
        else if kind == ND_POINTER_MOVED or kind == ND_POINTER_PRESSED or kind == ND_POINTER_RELEASED then
          if kind == ND_POINTER_PRESSED then pad.buttons = pad.buttons + 1 end if
          if kind == ND_POINTER_RELEASED and pad.buttons > 0 then pad.buttons = pad.buttons - 1 end if
          let x = dp_event_field(handle, "x_thousandths").unwrap_or(-1) as i32
          let y = dp_event_field(handle, "y_thousandths").unwrap_or(-1) as i32
          let target = hit(p, edge, x, y, can_view, image, keys, pad)
          if target != hover then
            # The pad has no hover treatment. Paint a stroke with the next
            # guest frame. A local repaint during a quick press and release
            # can otherwise retire the old image before the new panel arrives.
            if target != "move" then dirty = true end if
            hover = target
          end if
          let primary = dp_event_field(handle, "button").unwrap_or(0) == ND_BUTTON_LEFT
          # Leaving the original control, a second button or a delayed
          # event cancels the gesture, even if the cursor comes back.
          if pad_target(pressed) or layout_switch(pressed) then
            if pressed != target or not fresh_pointer(output, handle) or
               (kind != ND_POINTER_MOVED and not primary) then
              pressed = ""
              pad.dragging = false
              dirty = true
            else if pad.dragging and kind == ND_POINTER_MOVED then
              pad.x = x
              pad.y = y
              if streaming(p) then pad.source = p.frame_number end if
            end if
          end if
          if primary then
            if kind == ND_POINTER_PRESSED then
              if block_shortcuts then dirty = true end if
              block_shortcuts = false
              pressed = target
              if pad_target(target) or layout_switch(target) then
                if pad.buttons != 1 or not fresh_pointer(output, handle) then
                  pressed = ""
                else if target == "move" then
                  pad.sent_x = 0
                  pad.sent_y = 0
                  pad.source = ""
                  pad.start_x = x
                  pad.start_y = y
                  pad.x = x
                  pad.y = y
                  pad.dragging = true
                end if
              end if
            end if
            if kind == ND_POINTER_RELEASED then
              if pressed == target then
                action = target
                if pad_target(target) then
                  action = release_pad(pad, output, target, x, y, p)
                else if target == "typing" or layout_switch(target) then
                  if dp_output_field(output, "keyboard_focus").unwrap_or(0) == 1 then
                    # A pointer click alone does not cancel a pending host accent.
                    if target == "compose" and dp_output_field(output, "reset_text_input").unwrap_or(0) != 1 then
                      action = "missed"
                      block_shortcuts = true
                    else
                      keys.selected = if target == "plain" then "physical" else target end if
                      if target == "standard" then keys.selected = "typing" end if
                      keys.right_alt = false
                      keys.sequence = 0
                      if layout_switch(target) then action = target + " " + p.frame_number end if
                    end if
                  else
                    action = ""
                  end if
                else if starts_with(target, "tap ") then
                  action = target + " " + p.frame_number
                end if
              end if
              if pad.dragging then dirty = true end if
              pad.dragging = false
              pressed = ""
            end if
          end if
        else if kind == ND_TEXT_COMMITTED then
          action = guest_text(output, handle, p, image, keys)
          if action == "missed" then block_shortcuts = true end if
        else if kind == ND_KEY_PRESSED or kind == ND_KEY_RELEASED then
          let key = dp_event_field(handle, "keycode").unwrap_or(0)
          if kind == ND_KEY_RELEASED then
            if keys.right_alt and (key == 1073742054 or dp_event_field(handle, "key_position").unwrap_or(-1) == 230) then
              keys.right_alt = false
            end if
            if held == key then held = 0 end if
          else if not entry.editing and dp_event_field(handle, "key_repeat").unwrap_or(0) == 1 then
            # A held key must not cross a mode change, even Escape.
            held = key
          else if pad.active or pointer_view(p) then
            if key == 27 then
              action = "done"
              held = key
            else if key == 116 and pressed == "" and held == 0 then
              action = "theme"
              held = key
            end if
          else if keys.selected != "" then
            action = guest_press(output, handle, key, p, image, keys, layout_switch(pressed))
            if action == "missed" then block_shortcuts = true end if
            if key == 27 then held = key end if
          else if typing_view(p) or block_shortcuts then
            if key == 27 then
              block_shortcuts = false
              dirty = true
              if p.view != "desk" and not typing_view(p) then action = "back" end if
            end if
          else if p.view != "desk" then
            if held == 0 then
              held = key
              if key == 27 or key == 118 then action = "back" end if
              if key == 97 and image > 0 then action = watch_action(p) end if
              if key == 114 and not automatic(p) then action = "refresh" end if
              if key == 107 and image > 0 and automatic(p) then
                action = if p.view == "keys" then "done" else "keys" end if
              end if
              if key == 116 then action = "theme" end if
            end if
          else if entry.editing and p.pipe == "withdrawn" then
            if key == 27 or key == 13 then
              entry.editing = false
              dirty = true
            end if
          else if entry.editing then
            action = type_key(entry, key, dp_event_field(handle, "modifiers").unwrap_or(0))
            dirty = true
          else if held == 0 then
            held = key
            if key == 116 then action = "theme" end if
            if key == 102 and p.saved and p.review == "end" then action = "force" end if
            if key == 27 and (p.review != "none" or p.pipe == "busy") then action = "deny" end if
            if p.review == "none" and p.pipe != "busy" then
              if key == 118 and can_view then action = "preview" end if
              if key == 47 and p.pipe == "local" then action = "edit" end if
              if key == 112 then action = operation(p) end if
              if key == 113 then action = "end" end if
            end if
          end if
        end if
      end if
      # Release on interruption too, even after moving back to the origin.
      # Never wait for an image or send the unsampled tail of a stroke.
      if pad.carrying and not pad.dragging then
        if action == "" then action = "release" end if
        pad.carrying = false
        pad.selected = ""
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
        if action == "back" or action == "done" or action == "missed" then
          keys.selected = ""
          keys.right_alt = false
          pad.active = false
          pad.selected = ""
          pad.dragging = false
          pressed = ""
        end if
        if p.pipe == "withdrawn" then entry.editing = false end if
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
    Result.Ok(output) ->
      let mode = if arg_count() == 4 then arg(3) else "" end if
      if mode == "--setup" or mode == "--setup-once" then
        issue = configure(session, output, edge, arg(2), mode == "--setup-once")
      else if mode == "--catalogue" or mode == "--catalogue-once" then
        issue = show_catalogue(session, output, edge, arg(2), mode == "--catalogue-once")
      else if mode == "--history" or mode == "--history-once" then
        issue = show_history(session, output, edge, arg(2), mode == "--history-once")
      else if mode == "--hub" or mode == "--hub-once" then
        issue = show_hub(session, output, edge, arg(2), mode == "--hub-once")
      else if mode == "--library" or mode == "--library-once" then
        issue = show_library(session, output, edge, arg(2), mode == "--library-once")
      else if mode == "" or mode == "--once" or mode == "--dark" then
        issue = run(session, output, edge, arg(2), mode == "--once", mode == "--dark")
      else
        issue = "Unknown display mode."
      end if
  end match
  let closed = dp_close_session(session)
  if closed.is_error() then issue = closed.unwrap_error() end if
  if issue != "" then
    write_error(issue + "\n")
    return 1
  end if
  return 0
end fn
