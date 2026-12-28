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
    captured: vec_get(parts, 14).unwrap(), frame_number: vec_get(parts, 15).unwrap()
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
  let mut state = if live then "Running" else "Paused" end if
  if p.state == "prelaunch" then state = "Starting" end if
  label(c, 267, 392, state, text_label, role_ink)
  if can_view then button(c, 247, 449, "preview", "View screen", "V", false) end if
  row(c, edge, 545, "Processors", p.cpus + if p.cpus == "1" then " vCPU" else " vCPUs" end if)
  row(c, edge, 613, "Memory", p.memory + " MiB")
  row(c, edge, 681, "Acceleration", if p.engine == "kvm" then "KVM" else "TCG" end if)
  row(c, edge, 749, "Network", "Disconnected")
  let mode = if p.profile == "iso" then "Read only" else "Temporary overlay" end if
  row(c, edge, 817, "Storage", if p.saved then "Persistent disk" else mode end if)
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

fn automatic(p: panel) -> bool
  return p.view == "watch" or p.view == "keys" or p.view == "typing"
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

fn show_screen(output: i64, p: panel, dark: bool, hover: text, image: i32, can_type: bool, blocked: bool) -> text
  let typing = p.view == "typing"
  let c = desk_chrome(0, dark, hover, not typing and not blocked)
  let watching = automatic(p)
  if typing then
    c.page = ring(c.page, depth_surface, role_accent, 428, 50, 7, true)
    label(c, 446, 37, if p.notice == "pending" then "WAITING FOR FRAME" else "TYPING IN GUEST" end if,
          text_ambient, role_accent)
  else if p.view == "keys" then
    label(c, 434, 37, "GUEST KEYS", text_ambient, role_accent)
    let status = if p.notice == "pending" then "Waiting for frame" else p.notice end if
    if status != "-" then label(c, 551, 37, status, text_label, role_display) end if
  else
    label(c, 434, 37, "GUEST SCREEN", text_ambient, role_ink)
    if p.view == "watch" and can_type then label(c, 575, 37, "Auto refresh on", text_label, role_display) end if
  end if
  c.page = corner_marks(c.page, depth_surface, if typing then role_accent else role_line end if, 35, 118, 930, 664, 12)
  if image > 0 then
    c.page = content(c.page, depth_surface, 43, 128, 914, 644, image)
  else
    label(c, 373, 417, "Screen unavailable", text_reading, role_display)
    label(c, 373, 485, "Refresh or return to the controls.", text_label, role_ink)
  end if
  let prefix = if watching then "Frame " else "Still " end if
  let caption = if image > 0 then prefix + p.frame_number + "   /   " + p.captured else "No image" end if
  let state = if p.state == "paused" then "Guest paused" else "Guest running" end if
  if typing then
    label(c, 43, 829, if p.notice == "pending" then "Wait before typing" else "Keyboard connected to guest" end if,
          text_reading, role_display)
    button(c, 543, 808, "done", "Stop typing", "ESC", true)
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    label(c, 543, 945, "Esc or switching windows releases the keyboard.", text_label, role_ink)
  else if p.view == "watch" and can_type and image > 0 then
    button(c, 43, 808, "typing", "Type in guest", "", false)
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    if blocked then
      label(c, 543, 945, "Typing stopped. Click or press Esc for shortcuts.", text_label, role_accent)
    else if p.notice == "typing-stopped" then
      label(c, 543, 945, "Typing stopped. Check the guest before continuing.", text_label, role_accent)
    else
      label(c, 543, 945, "No input is sent to the guest.", text_label, role_ink)
    end if
  else if p.view == "keys" then
    key_row(c, image > 0 and p.notice != "pending")
    button(c, 543, 808, "done", "Done", "K", true)
    label(c, 43, 945, "Guest " + p.target + "   /   " + caption, text_label, role_ink)
    label(c, 543, 945, "Click to send one key. Your keyboard stays local.", text_label, role_ink)
  else
    label(c, 43, 833, caption + "   /   " + if watching then "Auto refresh on" else state end if,
          text_label, role_display)
    label(c, 43, 945, "Guest " + p.target + "   /   Generation " + p.generation, text_label, role_ink)
    label(c, 543, 945, if blocked then "Click or press Esc for shortcuts." else "No input is sent to the guest." end if,
          text_label, role_ink)
  end if
  if p.view == "watch" then
    button(c, 321, 808, "freeze", "Freeze", if blocked then "" else "A" end if, true)
    if image > 0 then button(c, 543, 808, "keys", "Guest keys", if blocked then "" else "K" end if, false) end if
  else if p.view != "keys" and not typing then
    if image > 0 and watch_action(p) != "" then
      button(c, 321, 808, "watch", "Auto refresh", "A", false)
    end if
    button(c, 543, 808, "refresh", "Refresh", "R", true)
  end if
  button(c, 765, 808, "back", "Back", if typing then "" else "ESC" end if, false)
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

fn hit(p: panel, edge: i32, x: i32, y: i32, can_view: bool, image: i32, can_type: bool) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  if p.view != "desk" then
    if y >= 808 and y <= 884 then
      if x >= 765 and x <= 957 then return "back" end if
      if p.view == "typing" then
        if x >= 543 and x <= 735 then return "done" end if
        return ""
      end if
      if p.view == "watch" and can_type and image > 0 and x >= 43 and x <= 235 then return "typing" end if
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

# Only a physical click starts typing. Ignore repeats and host chords,
# then let the host's fixed key table validate each numbered press.
fn guest_press(output: i64, handle: i64, key: i64, p: panel, image: i32, number: i64) -> text
  if key == 27 then return "done" end if
  let mods = dp_event_field(handle, "modifiers").unwrap_or(-1)
  let age = dp_event_field(handle, "key_age_ms").unwrap_or(-1)
  if key >= 1073742048 and key <= 1073742055 then return "" end if
  if (mods / 64) % 64 != 0 or (mods / 16384) % 2 != 0 then return "" end if
  if mods < 0 or dp_event_field(handle, "key_repeat").unwrap_or(-1) != 0 or age < 0 or age >= 500 or image <= 0 or
     p.view != "typing" or p.notice != "-" or dp_output_field(output, "keyboard_focus").unwrap_or(0) != 1 then
    return "missed"
  end if
  let shift = if mods % 4 != 0 then "1" else "0" end if
  return "press " + Convert.i64_to_text(number) + " " + p.frame_number + " " + Convert.i64_to_text(key) + " " + shift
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
  let mut armed = false
  let mut sequence: i64 = 0
  let mut block_shortcuts = false
  let mut image: i32 = 0
  let mut loaded = ""
  let mut reported = ""
  while true
    let read = read_text(path)
    if read.is_error() then return read.unwrap_error() end if
    let raw = read.unwrap()
    let fields = split(raw, "|")
    if vec_length(fields) != 16 then return "Invalid session snapshot." end if
    let storage = vec_get(fields, 12).unwrap()
    if storage != "saved" and storage != "temporary" then return "Invalid storage mode." end if
    let p = snapshot(fields)
    if p.view != "desk" and p.view != "preview" and p.view != "unavailable" and not automatic(p) then
      return "Invalid guest view."
    end if
    if revision != p.revision then
      pressed = ""
      hover = ""
      # A Watch click and suspension can cross in the two private pipes.
      if suspended and automatic(p) then
        writeln(p.revision + " back")
        flush()
      else if p.view == "typing" and not armed then
        writeln(p.revision + " done")
        flush()
      else if armed and p.view != "typing" then
        # A pause or a missed key can cut a word in half. Keep its
        # remaining letters out of the desk's power and review shortcuts.
        armed = false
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
        issue = show_screen(output, p, dark, hover, image, can_type, block_shortcuts)
        if issue != "" and image > 0 then
          # A replacement can retire the handle between input and submit.
          image = 0
          issue = show_screen(output, p, dark, hover, image, can_type, block_shortcuts)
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
    let event = dp_wait(session, if automatic(p) then 40 else 120 end if)
    if event.is_error() then return event.unwrap_error() end if
    let handle = event.unwrap()
    if handle != 0 then
      let kind = dp_event_field(handle, "kind").unwrap_or(-1)
      let mut action = ""
      if kind == ND_CLOSE_REQUESTED then
        action = if p.view == "desk" then "end" else "back" end if
      else if kind == ND_SESSION_SUSPENDED or kind == ND_SESSION_RESUMED or kind == ND_OUTPUT_CHANGED then
        if kind != ND_OUTPUT_CHANGED then suspended = kind == ND_SESSION_SUSPENDED end if
        if suspended and automatic(p) then
          action = "back"
          if armed then block_shortcuts = true end if
        else if armed and dp_event_field(handle, "keyboard_focus").unwrap_or(-1) == 0 then
          action = "done"
          block_shortcuts = true
        end if
        pressed = ""
        held = 0
        dirty = true
      else if not suspended and p.state != "prelaunch" then
        if kind == ND_POINTER_MOVED or kind == ND_POINTER_PRESSED or kind == ND_POINTER_RELEASED then
          let x = dp_event_field(handle, "x_thousandths").unwrap_or(-1) as i32
          let y = dp_event_field(handle, "y_thousandths").unwrap_or(-1) as i32
          let target = hit(p, edge, x, y, can_view, image, can_type)
          if target != hover then
            dirty = true
            hover = target
          end if
          if dp_event_field(handle, "button").unwrap_or(0) == ND_BUTTON_LEFT then
            if kind == ND_POINTER_PRESSED then
              if block_shortcuts then dirty = true end if
              block_shortcuts = false
              pressed = target
            end if
            if kind == ND_POINTER_RELEASED then
              if pressed == target then
                action = target
                if target == "typing" then
                  if dp_output_field(output, "keyboard_focus").unwrap_or(0) == 1 then
                    armed = true
                    sequence = 0
                  else
                    action = ""
                  end if
                else if starts_with(target, "tap ") then
                  action = target + " " + p.frame_number
                end if
              end if
              pressed = ""
            end if
          end if
        else if kind == ND_KEY_PRESSED or kind == ND_KEY_RELEASED then
          let key = dp_event_field(handle, "keycode").unwrap_or(0)
          if kind == ND_KEY_RELEASED then
            if held == key then held = 0 end if
          else if not entry.editing and dp_event_field(handle, "key_repeat").unwrap_or(0) == 1 then
            # A held key must not cross a mode change, even Escape.
            held = key
          else if armed then
            action = guest_press(output, handle, key, p, image, sequence + 1)
            if starts_with(action, "press ") then sequence = sequence + 1 end if
            if action == "missed" then block_shortcuts = true end if
            if key == 27 then held = key end if
          else if p.view == "typing" or block_shortcuts then
            if key == 27 then
              block_shortcuts = false
              dirty = true
              if p.view != "desk" and p.view != "typing" then action = "back" end if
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
        if action == "back" or action == "done" or action == "missed" then armed = false end if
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
