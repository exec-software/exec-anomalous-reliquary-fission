# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_setup

import nil.std.core
import nil.std.collections
import nil.std.io
import nil.std.text
import lambda.surface.scene
import lambda.linux.display
import nildisplay
import fission_widgets
import fission_present
import fission_storage

# These are display choices, never a media path or a grant.
struct settings
  profile: text
  memory: i64
  cores: i64
  kvm: bool
  file: text
  size: text
  hardware: bool
  assistant: bool
  console: text
  dark: bool
  storage: text
  capacity: i64
  cdrom: text
  notice: text
  digest_top: text
  digest_bottom: text
  remember: bool
  packed_size: text
  firmware: text
  switchable: bool
  variables: bool
  qcow2: bool
  relative: bool
  gpu: bool
  clipboard: bool
end struct

fn can_attach(p: settings) -> bool
  return p.storage == "saved" and (p.profile == "anomalous" or p.profile == "lambda")
end fn

fn toggle(c: canvas, x: i32, y: i32, name: text, value: text, action: text, on: bool)
  label(c, x, y + 20, name, text_label, role_ink)
  label(c, x + 159, y + 20, value, text_label, role_display)
  let mut ink = if on then role_accent else role_line end if
  if c.hover == action and action != "" then ink = role_display end if
  c.page = fill(c.page, depth_surface, ink, x + 367, y + 14, 46, 36)
  let offset = if on then 393 else 371 end if
  c.page = fill(c.page, depth_surface, role_field, x + offset, y + 20, 16, 24)
end fn

# Recovery returns the operator to a separate setup review with the
# new machine still powered off.
fn draw_recovery(output: i64, p: settings, edge: i32, c: canvas) -> text
  let archive = p.storage == "archive"
  if archive then
    label(c, 43, 154, "PORTABLE ARCHIVE", text_ambient, role_ink)
  else
    button(c, 43, 131, "usage", "Folder usage", "U", false)
    button(c, 265, 131, "archive", "Archive", "E", false)
  end if
  c.page = corner_marks(c.page, depth_surface, role_line, 43, 228, 173, 258, 10)
  for level in [0, 1, 2]
    let offset = (level as i32) * 17
    let ink = if level == 2 then role_accent else role_line end if
    let left = 75 + offset
    let top = 312 - offset
    c.page = fill(c.page, depth_surface, role_field, left, top, 77, 124)
    stroke(c, left, top, left + 77, top, ink)
    stroke(c, left, top, left, top + 124, ink)
    stroke(c, left, top + 124, left + 77, top + 124, ink)
    stroke(c, left + 77, top + 124, left + 77, top, ink)
  end for
  if archive then
    stroke(c, 147, 305, 147, 354, role_accent)
    stroke(c, 131, 331, 147, 354, role_accent)
    stroke(c, 163, 331, 147, 354, role_accent)
    stroke(c, 128, 372, 166, 372, role_accent)
  else
    c.page = ring(c.page, depth_surface, role_accent, 147, 340, 22, false)
    stroke(c, 147, 319, 147, 340, role_accent)
    stroke(c, 147, 340, 157, 353, role_accent)
  end if
  label(c, 247, 257, if p.profile == "lambda" then "QCOW2 disk" else "Raw disk" end if, text_reading, role_display)
  label(c, 247, 328, p.size + if archive then " capacity" else "   /   x86-64" end if, text_label, role_ink)
  label(c, 247, 392, if archive then p.packed_size + " compressed" else "Read-only snapshot" end if, text_label, role_ink)
  if p.variables then label(c, 247, 455, "UEFI settings included", text_label, role_accent) end if
  label(c, 43, 532, p.file, text_label, role_display)
  stroke(c, 43, 600, edge - 43, 600, role_line)
  label(c, 43, 641, if p.variables then "Restore checks the disk and UEFI settings."
        else if archive then "Restore checks both the archive and disk."
        else "Restore verifies the copy before saving it." end if end if, text_label, role_ink)
  label(c, 43, 695, if p.notice == "-" then "Use Check disk to verify without restoring." else p.notice end if,
        text_label, if p.notice == "-" then role_ink else role_accent end if)
  button(c, 43, 779, "choose", "Change file", "O", false)
  button(c, 265, 779, "check", "Check disk", "C", false)

  let x = edge + 43
  label(c, x, 154, "RECOVERY", text_ambient, role_ink)
  label(c, x, 222, "Restore a copy", text_reading, role_display)
  if archive then
    label(c, x, 330, "Choose a private Linux folder for the", text_label, role_ink)
    label(c, x, 378, "new machine. The archive stays intact.", text_label, role_ink)
    label(c, x, 450, "Only restore archives you trust.", text_label, role_accent)
  else
    label(c, x, 330, "Choose a name for the new machine.", text_label, role_ink)
    label(c, x, 390, "Your original machine and this snapshot", text_label, role_ink)
    label(c, x, 438, "will stay unchanged.", text_label, role_ink)
  end if
  stroke(c, x, 514, 957, 514, role_line)
  label(c, x, 558, "RECORDED DISK SHA-256", text_ambient, role_ink)
  label(c, x, 615, p.digest_top, text_label, role_display)
  label(c, x, 657, p.digest_bottom, text_label, role_display)
  button(c, x, 779, "restore", "Restore", "R", true)
  button(c, x + 222, 779, "cancel", "Cancel", "ESC", false)
  label(c, 43, 945, "Offline recovery", text_label, role_ink)
  label(c, x, 945, "Review settings before starting the guest", text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn draw_console(output: i64, p: settings, edge: i32, hover: text) -> text
  let c = desk_frame(edge, p.dark, hover)
  let x = edge + 43
  label(c, 43, 154, "SEPARATE WINDOW", text_ambient, role_ink)
  label(c, 43, 229, "Linux console", text_reading, role_display)
  label(c, 43, 322, "Move the pointer across the window edge", text_label, role_ink)
  label(c, 43, 368, "once Linux detects the USB tablet.", text_label, role_ink)
  label(c, 43, 414, "Use Relative for older guests.", text_label, role_ink)
  stroke(c, 43, 514, 457, 514, role_line)
  label(c, 43, 564, "Clipboard access", text_reading, role_display)
  label(c, 43, 652, "Only share with a trusted guest.", text_label, role_accent)
  label(c, 43, 709, "New text you copy in either desktop", text_label, role_ink)
  label(c, 43, 755, "can replace the other clipboard.", text_label, role_ink)
  label(c, 43, 801, "This includes passwords.", text_label, role_ink)
  label(c, x, 154, "FOR THIS LAUNCH", text_ambient, role_ink)
  toggle(c, x, 222, "Mouse", if p.relative then "Relative   /   M" else "Tablet   /   M" end if,
         "mouse", not p.relative)
  stroke(c, x, 320, 957, 320, role_line)
  toggle(c, x, 357, "3D graphics", if p.gpu then "On   /   G" else "Off   /   G" end if, "gpu", p.gpu)
  label(c, x, 449, "Needs host OpenGL and guest VirGL.", text_label, role_ink)
  stroke(c, x, 514, 957, 514, role_line)
  toggle(c, x, 551, "Clipboard", if p.clipboard then "Shared   /   C" else "Off   /   C" end if,
         "share", p.clipboard)
  label(c, x, 643, "Needs spice-vdagent in the guest.", text_label, role_ink)
  button(c, x, 779, "done", "Done", "ESC", true)
  label(c, 43, 945, "Return to setup to start the guest.", text_label, role_ink)
  label(c, x, 945, "These choices are never saved.", text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn console_target(edge: i32, x: i32, y: i32) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  let pos = x - edge - 43
  if pos < 0 or pos > 413 then return "" end if
  if y >= 222 and y <= 287 then return "mouse" end if
  if y >= 357 and y <= 422 then return "gpu" end if
  if y >= 551 and y <= 616 then return "share" end if
  if pos <= 192 and y >= 779 and y <= 855 then return "done" end if
  return ""
end fn

fn console_key(key: i64) -> text
  if key == 27 or key == 13 then return "done" end if
  if key == 109 then return "mouse" end if
  if key == 103 then return "gpu" end if
  if key == 99 then return "share" end if
  if key == 116 then return "theme" end if
  return ""
end fn

fn draw_setup(output: i64, p: settings, edge: i32, hover: text) -> text
  let c = desk_frame(edge, p.dark, hover)
  if p.storage == "snapshot" or p.storage == "archive" then return draw_recovery(output, p, edge, c) end if
  let saved = p.storage == "saved"
  let creating = p.storage == "create"
  if saved then
    sized_button(c, 43, 131, 120, "usage", "Usage", "U", false)
    sized_button(c, 178, 131, 120, "archive", "Archive", "E", false)
    sized_button(c, 313, 131, 144, "snapshot", "Snapshot", "B", false)
  else
    label(c, 43, 154, "BOOT IMAGE", text_ambient, role_ink)
    if creating and p.profile == "iso" then
      sized_button(c, 247, 131, 210, "format", if p.qcow2 then "Disk format   /   QCOW2"
                   else "Disk format   /   Raw" end if, "Q", false)
    end if
  end if
  machine(c, true)
  let mut medium = "Raw disk"
  if p.profile == "lambda" then medium = "QCOW2 disk" end if
  if p.profile == "iso" then medium = "Boot CD" end if
  label(c, 247, 257, medium, text_reading, role_display)
  label(c, 247, 328, p.size + "   /   x86-64", text_label, role_ink)
  let firmware = if p.firmware == "uefi" then "UEFI" else "BIOS" end if
  if p.switchable then
    sized_button(c, 247, 371, 210, "firmware", "Boot with " + firmware, "F", false)
  else
    label(c, 247, 392, firmware + " boot only", text_label, role_display)
  end if
  if p.firmware == "uefi" then
    label(c, 247, 461, "Secure Boot off", text_label, role_ink)
  end if
  if p.variables then
    label(c, 43, 498, "Backups include saved UEFI settings.", text_label, role_ink)
  else if p.firmware == "uefi" then
    label(c, 247, 498, if saved or creating then "UEFI settings persist."
          else "UEFI settings reset on exit." end if, text_label, role_ink)
  end if
  label(c, 43, 552, p.file, text_label, role_display)
  stroke(c, 43, 600, edge - 43, 600, role_line)
  if saved then
    label(c, 43, 641, if p.profile == "lambda" and p.cdrom != "-" then "Disk writes persist. Requires a VirtIO driver."
          else "Writes go directly to this machine's disk." end if, text_label, role_ink)
    if p.cdrom != "-" then
      label(c, 43, 695, "CD   /   " + p.cdrom, text_label, role_accent)
    else
      label(c, 43, 695, "Boot from the saved disk.", text_label, role_ink)
    end if
    if can_attach(p) then
      button(c, 265, 779, "cdrom", if p.cdrom == "-" then "Attach ISO" else "Eject ISO" end if, "I", false)
    end if
  else
    if creating and p.profile == "iso" then
      label(c, 43, 627, if p.qcow2 then "The guest needs a VirtIO disk driver."
            else "Install from this CD onto a new saved disk." end if, text_label, role_accent)
      step(c, 43, 679, "New disk", Convert.i64_to_text(p.capacity) + " GiB",
           if p.capacity > 1 then "smaller" else "" end if, if p.capacity < 256 then "larger" else "" end if)
    else if creating then
      label(c, 43, 641, "Keep changes in an independent copy.", text_label, role_accent)
      label(c, 43, 695, "The original disk stays unchanged.", text_label, role_ink)
    else
      label(c, 43, 641, "The original image stays unchanged.", text_label, role_ink)
      label(c, 43, 695, "Ending the session discards all guest changes.", text_label, role_ink)
    end if
    button(c, 265, 779, "storage", if creating then "Use temporary" else "Save machine" end if, "K", false)
  end if
  button(c, 43, 779, "choose", if saved then "Change file" else "Change image" end if, "O", false)

  let x = edge + 43
  if saved or creating then
    label(c, x, 154, "DEFAULTS   /   MEMORY, PROCESSORS AND ACCELERATION", text_ambient, role_ink)
    if saved then
      button(c, x, 207, "save", "Save defaults", "D", false)
      button(c, x + 222, 207, "reset", "Reset defaults", "R", false)
    else
      toggle(c, x, 212, "Save defaults", if p.remember then "On   /   D" else "Off   /   D" end if,
             "remember", p.remember)
    end if
  else
    label(c, x, 154, "MACHINE SETTINGS", text_ambient, role_ink)
    label(c, x, 222, "New session", text_reading, role_display)
  end if
  step(c, x, 318, "Memory", Convert.i64_to_text(p.memory) + " MiB",
       if p.memory > 64 then "less" else "" end if, if p.memory < 16384 then "more" else "" end if)
  step(c, x, 418, "Processors", Convert.i64_to_text(p.cores) + if p.cores == 1 then " vCPU" else " vCPUs" end if,
       if p.cores > 1 then "fewer" else "" end if, if p.cores < 8 then "add" else "" end if)
  stroke(c, x, 514, 957, 514, role_line)
  let engine = if p.kvm then "KVM" else "TCG" end if
  toggle(c, x, 545, "Acceleration", if p.hardware then engine else "TCG only" end if,
         if p.hardware then "engine" else "" end if, p.kvm)
  if p.console == "1" then
    sized_button(c, x, 639, 142, "options", "Options", "G", false)
  else
    label(c, x, 665, "Guest display", text_label, role_ink)
  end if
  let mode = if p.console == "1" then "Separate window"
             else if p.console == "2" then "Local stream" else "Desk preview" end if end if
  sized_button(c, x + 159, 639, 254, "console", mode, "V", false)
  if p.console == "1" then
    let mouse = if p.relative then "Relative" else "Tablet" end if
    let video = if p.gpu then "3D on" else "3D off" end if
    let share = if p.clipboard then "Clipboard shared" else "Clipboard off" end if
    label(c, x, 733, mouse + "   /   " + video + "   /   " + share, text_label,
          if p.clipboard then role_accent else role_ink end if)
  end if
  button(c, x, 779, "start", if creating then "Save and start" else "Start guest" end if, "S", true)
  button(c, x + 222, 779, "cancel", "Cancel", "ESC", false)
  if p.notice == "-" and p.console == "2" then
    label(c, 43, 945, "After boot, press V and then A to stream.", text_label, role_ink)
  else if p.notice == "-" then
    label(c, 43, 945, "Network disconnected", text_label, role_ink)
  else
    label(c, 43, 945, p.notice, text_label, role_accent)
  end if
  label(c, x, 945, if p.assistant then "Local assistant   /   Review every request" else "Assistant off" end if,
        text_label, role_ink)
  return present_desk(output, c.page, c.words)
end fn

fn target_at(p: settings, edge: i32, x: i32, y: i32) -> text
  if x >= 842 and x <= 966 and y >= 16 and y <= 84 then return "theme" end if
  let recovery = p.storage == "snapshot" or p.storage == "archive"
  if y >= 131 and y <= 207 then
    if p.storage == "saved" then
      if x >= 43 and x <= 163 then return "usage" end if
      if x >= 178 and x <= 298 then return "archive" end if
      if x >= 313 and x <= 457 then return "snapshot" end if
    else if p.storage == "snapshot" then
      if x >= 43 and x <= 235 then return "usage" end if
      if x >= 265 and x <= 457 then return "archive" end if
    else if p.storage == "create" and p.profile == "iso" and x >= 247 and x <= 457 then
      return "format"
    end if
  end if
  let pos = x - edge - 43
  if y >= 207 and y <= 283 then
    if p.storage == "saved" then
      if pos >= 0 and pos <= 192 then return "save" end if
      if pos >= 222 and pos <= 414 then return "reset" end if
    else if p.storage == "create" and pos >= 0 and pos <= 413 then
      return "remember"
    end if
  end if
  if y >= 779 and y <= 855 then
    if x >= 43 and x <= 235 then return "choose" end if
    if x >= 265 and x <= 457 then
      if recovery then return "check" end if
      if p.storage != "saved" then return "storage" end if
      if can_attach(p) then return "cdrom" end if
    end if
    if pos >= 0 and pos <= 192 then
      return if recovery then "restore" else "start" end if
    end if
    if pos >= 222 and pos <= 414 then return "cancel" end if
  end if
  if recovery then return "" end if
  if p.switchable and x >= 247 and x <= 457 and y >= 371 and y <= 447 then return "firmware" end if
  if p.storage == "create" and p.profile == "iso" and y >= 679 and y <= 744 then
    if x >= 353 and x <= 399 and p.capacity > 1 then return "smaller" end if
    if x >= 410 and x <= 456 and p.capacity < 256 then return "larger" end if
  end if
  let minus = pos >= 310 and pos <= 356
  let plus = pos >= 367 and pos <= 413
  if y >= 318 and y <= 383 then
    if minus and p.memory > 64 then return "less" end if
    if plus and p.memory < 16384 then return "more" end if
  else if y >= 418 and y <= 483 then
    if minus and p.cores > 1 then return "fewer" end if
    if plus and p.cores < 8 then return "add" end if
  else if pos >= 0 and pos <= 413 then
    if y >= 545 and y <= 610 and p.hardware then return "engine" end if
    if pos <= 142 and y >= 639 and y <= 715 and p.console == "1" then return "options" end if
    if pos >= 159 and y >= 639 and y <= 715 then return "console" end if
  end if
  return ""
end fn

fn key_action(key: i64, storage: text) -> text
  if key == 27 then return "cancel" end if
  if key == 111 then return "choose" end if
  if key == 116 then return "theme" end if
  if storage == "saved" or storage == "snapshot" then
    if key == 117 then return "usage" end if
    if key == 101 then return "archive" end if
  end if
  if storage == "snapshot" or storage == "archive" then
    if key == 114 then return "restore" end if
    if key == 99 then return "check" end if
    return ""
  end if
  if storage == "saved" then
    if key == 98 then return "snapshot" end if
    if key == 100 then return "save" end if
    if key == 114 then return "reset" end if
  end if
  if key == 100 and storage == "create" then return "remember" end if
  if key == 113 and storage == "create" then return "format" end if
  if key == 115 then return "start" end if
  if key == 102 then return "firmware" end if
  if key == 109 then return "more" end if
  if key == 110 then return "less" end if
  if key == 99 then return "add" end if
  if key == 120 then return "fewer" end if
  if key == 97 then return "engine" end if
  if key == 118 then return "console" end if
  if key == 103 then return "options" end if
  if key == 107 then return "storage" end if
  if key == 105 then return "cdrom" end if
  if key == 91 then return "smaller" end if
  if key == 93 then return "larger" end if
  return ""
end fn

# A CLI default can be any whole MiB in range. Move from it to the
# adjacent standard step without crossing the launch limits.
fn memory_step(current: i64, upward: bool) -> i64
  let mut amount: i64 = 64
  while amount < 16384
    if upward and amount > current then return amount end if
    if not upward and amount * 2 >= current then return amount end if
    amount = amount * 2
  end while
  return amount
end fn

pub fn configure(session: i64, output: i64, edge: i32, path: text, once: bool) -> text
  let read = read_text(path)
  if read.is_error() then return read.unwrap_error() end if
  let parts = split(read.unwrap(), "|")
  let total = vec_length(parts)
  if total < 17 then return "Invalid machine settings." end if
  let tail = vec_get(parts, total - 1).unwrap()
  let extra = total >= 20 and total <= 21 and tail.len() == 9 and substring(tail, 0, 6) == "linux-"
  let count = if extra then total - 1 else total end if
  let options = if extra then substring(tail, 6, 3) else "000" end if
  # A saved store and an ISO's new disk choice are mutually exclusive.
  let variables = count >= 18 and count <= 20 and vec_get(parts, count - 1).unwrap() == "uefi-vars"
  let qcow2 = count == 20 and vec_get(parts, 19).unwrap() == "qcow2"
  let fields = if variables or qcow2 then count - 1 else count end if
  let reviewing = fields == 24
  let archive = fields == 18
  let boot = fields == 19
  if fields != 17 and not reviewing and not archive and not boot then return "Invalid machine settings." end if
  let firmware = if boot then vec_get(parts, 17).unwrap() else "bios" end if
  let modes = if boot then vec_get(parts, 18).unwrap() else "bios" end if
  if (firmware != "bios" and firmware != "uefi") or (modes != "both" and modes != firmware) then
    return "Invalid boot firmware."
  end if
  let console = vec_get(parts, 8).unwrap()
  if console != "1" and console != "0" and console != "2" then return "Invalid guest display." end if
  if extra and (not boot or console != "1" or
      (options != "000" and options != "001" and options != "010" and options != "011" and
       options != "100" and options != "101" and options != "110" and options != "111")) then
    return "Invalid console options."
  end if
  let folder = folder_values(parts)
  let p = settings {
    profile: vec_get(parts, 0).unwrap(), memory: Convert.try_to_i64(vec_get(parts, 1).unwrap()).unwrap_or(0),
    cores: Convert.try_to_i64(vec_get(parts, 2).unwrap()).unwrap_or(0), kvm: vec_get(parts, 3).unwrap() == "kvm",
    file: vec_get(parts, 4).unwrap(), size: vec_get(parts, 5).unwrap(),
    hardware: vec_get(parts, 6).unwrap() == "1", assistant: vec_get(parts, 7).unwrap() == "1",
    console: console, dark: vec_get(parts, 9).unwrap() == "1",
    storage: vec_get(parts, 10).unwrap(), capacity: Convert.try_to_i64(vec_get(parts, 11).unwrap()).unwrap_or(0),
    cdrom: vec_get(parts, 12).unwrap(), notice: vec_get(parts, 13).unwrap(),
    digest_top: vec_get(parts, 14).unwrap(), digest_bottom: vec_get(parts, 15).unwrap(),
    remember: vec_get(parts, 16).unwrap() == "1",
    packed_size: if archive then vec_get(parts, 17).unwrap() else "" end if,
    firmware: firmware, switchable: modes == "both", variables: variables, qcow2: qcow2,
    relative: char_at(options, 0) == "1", gpu: char_at(options, 1) == "1", clipboard: char_at(options, 2) == "1"
  }
  if boot and p.storage != "saved" and p.storage != "temporary" and p.storage != "create" then
    return "Invalid boot settings."
  end if
  if (p.storage == "archive") != archive then return "Invalid archive settings." end if
  if variables and not archive and p.storage != "snapshot" and not (boot and p.storage == "saved") then
    return "Invalid UEFI settings."
  end if
  if qcow2 and (p.storage != "create" or p.profile != "iso") then return "Invalid disk format." end if
  if reviewing and ((p.storage != "saved" and p.storage != "snapshot") or not valid_folder(folder)) then
    return "Invalid folder usage."
  end if
  let mut hover = ""
  let mut pressed = ""
  let mut held: i64 = 0
  let mut dirty = true
  let mut suspended = false
  let mut editing = false
  while true
    if dirty and not suspended then
      let theme = set_theme(output, p.dark)
      if theme != "" then return theme end if
      let issue = if reviewing then draw_folder(output, folder, edge, p.dark, hover)
                  else if editing then draw_console(output, p, edge, hover)
                  else draw_setup(output, p, edge, hover) end if end if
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
        let target = if reviewing then folder_target(folder, edge, x, y)
                     else if editing then console_target(edge, x, y) else target_at(p, edge, x, y) end if end if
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
          action = if reviewing then folder_key(key)
                   else if editing then console_key(key) else key_action(key, p.storage) end if end if
        end if
      end if
    end if
    let released = dp_release_event(handle)
    if released.is_error() then return released.unwrap_error() end if
    if reviewing then
      let reply = folder_action(folder, action)
      if reply != "" then
        writeln(reply)
        return ""
      end if
      if action == "theme" then p.dark = not p.dark end if
      if action != "" then dirty = true end if
      continue
    end if
    if action == "options" and boot and p.console == "1" then
      editing = true
      hover = ""
      pressed = ""
      dirty = true
      continue
    end if
    if editing and action != "cancel" then
      if action == "mouse" then p.relative = not p.relative end if
      if action == "gpu" then p.gpu = not p.gpu end if
      if action == "share" then p.clipboard = not p.clipboard end if
      if action == "theme" then p.dark = not p.dark end if
      if action == "done" then
        editing = false
        hover = ""
        pressed = ""
      end if
      if action != "" then dirty = true end if
      continue
    end if
    if action == "start" or action == "choose" or action == "snapshot" or action == "restore" or action == "check" or
       action == "save" or action == "reset" or action == "usage" or action == "archive" or
       (action == "cdrom" and can_attach(p)) then
      let engine = if p.kvm then "kvm" else "tcg" end if
      let dark = if p.dark then "1" else "0" end if
      let keep = if p.storage == "create" and p.remember then " remember" else "" end if
      let mode = if boot then " " + p.firmware else "" end if
      let disk = if p.qcow2 then " qcow2" else "" end if
      let mut integration = ""
      if p.relative or p.gpu or p.clipboard then
        integration = " linux-" + (if p.relative then "1" else "0" end if) +
                      (if p.gpu then "1" else "0" end if) + (if p.clipboard then "1" else "0" end if)
      end if
      writeln(action + " " + Convert.i64_to_text(p.memory) + " " + Convert.i64_to_text(p.cores) +
              " " + engine + " " + p.console + " " + dark + " " + p.storage + " " +
              Convert.i64_to_text(p.capacity) + keep + mode + disk + integration)
      return ""
    else if action == "cancel" then
      writeln(action)
      return ""
    end if
    if action == "less" and p.memory > 64 then p.memory = memory_step(p.memory, false) end if
    if action == "more" and p.memory < 16384 then p.memory = memory_step(p.memory, true) end if
    if action == "fewer" and p.cores > 1 then p.cores = p.cores - 1 end if
    if action == "add" and p.cores < 8 then p.cores = p.cores + 1 end if
    if action == "engine" and p.hardware then p.kvm = not p.kvm end if
    if action == "firmware" and p.switchable then
      p.firmware = if p.firmware == "uefi" then "bios" else "uefi" end if
    end if
    if p.storage == "saved" and (action == "more" or action == "less" or action == "add" or
       action == "fewer" or action == "engine") then
      p.notice = "Changes apply once unless you save defaults."
    end if
    if action == "remember" and p.storage == "create" then p.remember = not p.remember end if
    if action == "storage" and p.storage != "saved" then
      p.remember = false
      p.qcow2 = false
      p.storage = if p.storage == "create" then "temporary" else "create" end if
    end if
    if p.storage == "create" and p.profile == "iso" then
      if action == "format" then p.qcow2 = not p.qcow2 end if
      if action == "smaller" and p.capacity > 1 then p.capacity = p.capacity / 2 end if
      if action == "larger" and p.capacity < 256 then p.capacity = p.capacity * 2 end if
    end if
    if action == "console" then
      p.relative = false
      p.gpu = false
      p.clipboard = false
      p.console = if p.console == "1" then "0" else if p.console == "0" then "2" else "1" end if end if
    end if
    if action == "theme" then p.dark = not p.dark end if
    if action != "" then dirty = true end if
  end while
  return ""
end fn
