# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission
import nil.std.core

pub fn host_status() -> text
  return "Fission supports disposable and saved x86-64 machines. Use fission status to check the Linux host."
end fn

# The provider identifies media through an open descriptor. A package or
# guest cannot choose a host path, a driver or a list of QEMU flags.
pub struct launch_plan
  profile: text
  memory_mib: i64
  cpus: i64
  accelerator: text
end struct

fn resource(request: text, fallback: i64) -> i64
  if request == "auto" then return fallback end if
  let amount = Convert.try_to_i64(request).unwrap_or(-1)
  if Convert.i64_to_text(amount) != request then return -1 end if
  return amount
end fn

pub fn plan_launch(media: text, memory: text, cores: text, requested: text,
                   kvm_available: bool) -> Result<launch_plan, text>
  let mut profile = "iso"
  let mut default_memory: i64 = 512
  let mut default_cores: i64 = 1
  if media == "raw" then
    profile = "anomalous"
    default_memory = 256
  else if media == "qcow2" then
    profile = "lambda"
    default_memory = 2048
    default_cores = 2
  else if media != "iso" then
    return Result.Error("Unsupported boot medium.")
  end if
  let ram = resource(memory, default_memory)
  let cpus = resource(cores, default_cores)
  if ram < 64 or ram > 16384 then
    return Result.Error("Memory must be a whole number from 64 to 16384 MiB.")
  end if
  if cpus < 1 or cpus > 8 then
    return Result.Error("Choose between 1 and 8 virtual CPUs.")
  end if
  let mut accelerator = requested
  if accelerator == "auto" then
    accelerator = if kvm_available then "kvm" else "tcg" end if
  end if
  if accelerator == "kvm" and not kvm_available then
    return Result.Error("KVM is unavailable. Choose tcg for software emulation.")
  end if
  if accelerator != "kvm" and accelerator != "tcg" then
    return Result.Error("Choose auto, kvm or tcg for acceleration.")
  end if
  return Result.Ok(launch_plan {
    profile: profile, memory_mib: ram, cpus: cpus, accelerator: accelerator
  })
end fn

# The host describes the actual boot source, including an attached
# installer. A dual disc keeps the same default as earlier releases.
pub fn boot_firmware(modes: text, requested: text, ovmf: bool) -> Result<text, text>
  if modes != "bios" and modes != "uefi" and modes != "both" then
    return Result.Error("No supported firmware for this medium.")
  end if
  let mut selected = requested
  if requested == "auto" then
    selected = if modes == "uefi" then "uefi" else "bios" end if
  end if
  if selected != "bios" and selected != "uefi" then
    return Result.Error("Choose auto, bios or uefi for firmware.")
  end if
  if modes != "both" and selected != modes then
    return Result.Error("The disc has no compatible boot entry for this firmware.")
  end if
  if selected == "uefi" and not ovmf then
    return Result.Error("UEFI needs the x86-64 OVMF 4 MiB firmware and variable template in /usr/share/OVMF.")
  end if
  return Result.Ok(selected)
end fn

# This predicts the next allowed state. Only a new observation from the
# provider can confirm it. Machine state conveys no caller authority.
pub fn next_state(observed: text, action: text) -> Result<text, text>
  if observed == "prelaunch" and action == "start" then return Result.Ok("running") end if
  if observed != "running" and observed != "paused" then
    return Result.Error("The session is outside a controllable state.")
  end if
  if action == "status" or action == "screen" then return Result.Ok(observed) end if
  if observed == "running" and (action == "guest-key" or action == "guest-type" or
                                action == "guest-move" or action == "guest-click" or
                                action == "guest-drag" or action == "guest-scroll" or
                                action == "guest-live-drag") then
    return Result.Ok("running")
  end if
  if action == "shutdown" then return Result.Ok("stopped") end if
  if observed == "running" and action == "pause" then return Result.Ok("paused") end if
  if observed == "paused" and action == "resume" then return Result.Ok("running") end if
  return Result.Error("That command is unavailable while the guest is " + observed + ".")
end fn

test "guest keys require a running machine and do not change its state"
  assert.equal(next_state("running", "guest-key").unwrap(), "running")
  for state in ["prelaunch", "paused", "stopped", "internal-error"]
    assert.true(next_state(state, "guest-key").is_error())
  end for
  assert.true(next_state("running", "send-key").is_error())
end test

test "local typing requires a running machine and a planned operation"
  assert.equal(next_state("running", "guest-type").unwrap(), "running")
  for state in ["prelaunch", "paused", "stopped", "internal-error"]
    assert.true(next_state(state, "guest-type").is_error())
  end for
  assert.true(next_state("running", "input-send-event").is_error())
end test

test "guest pointer movement, clicks, dragging and scrolling require a running machine"
  for action in ["guest-move", "guest-click", "guest-drag", "guest-scroll", "guest-live-drag"]
    assert.equal(next_state("running", action).unwrap(), "running")
    for state in ["prelaunch", "paused", "stopped", "internal-error"]
      assert.true(next_state(state, action).is_error())
    end for
  end for
  assert.true(next_state("running", "guest-down").is_error())
  assert.true(next_state("running", "guest-up").is_error())
  assert.true(next_state("running", "wheel-up").is_error())
  assert.true(next_state("running", "wheel-down").is_error())
end test

test "firmware selection respects the boot source and never falls back from UEFI"
  assert.equal(boot_firmware("bios", "auto", false).unwrap(), "bios")
  assert.equal(boot_firmware("both", "auto", true).unwrap(), "bios")
  assert.equal(boot_firmware("uefi", "auto", true).unwrap(), "uefi")
  assert.equal(boot_firmware("both", "uefi", true).unwrap(), "uefi")
  assert.equal(boot_firmware("both", "bios", false).unwrap(), "bios")
  assert.true(boot_firmware("uefi", "auto", false).is_error())
  assert.true(boot_firmware("both", "uefi", false).is_error())
  assert.true(boot_firmware("uefi", "bios", true).is_error())
  assert.true(boot_firmware("bios", "uefi", true).is_error())
  assert.true(boot_firmware("unknown", "auto", true).is_error())
  assert.true(boot_firmware("both", "file", true).is_error())
end test

test "choose media profiles and provide a software fallback"
  let raw = plan_launch("raw", "auto", "auto", "auto", false).unwrap()
  assert.equal(raw.profile, "anomalous")
  assert.equal(raw.memory_mib, 256)
  assert.equal(raw.accelerator, "tcg")
  let desktop = plan_launch("qcow2", "auto", "auto", "auto", true).unwrap()
  assert.equal(desktop.cpus, 2)
  assert.equal(desktop.memory_mib, 2048)
  assert.equal(desktop.profile, "lambda")
  assert.equal(desktop.accelerator, "kvm")
  let disc = plan_launch("iso", "1024", "4", "tcg", true).unwrap()
  assert.equal(disc.profile, "iso")
  assert.equal(disc.memory_mib, 1024)
  assert.equal(disc.cpus, 4)
  assert.equal(disc.accelerator, "tcg")
end test

test "reject unknown formats and unavailable or excessive resources"
  assert.true(plan_launch("path", "auto", "auto", "auto", true).is_error())
  assert.true(plan_launch("iso", "64", "1", "kvm", false).is_error())
  assert.true(plan_launch("iso", "64", "1", "-device", true).is_error())
  assert.true(plan_launch("raw", "16385", "1", "auto", true).is_error())
  assert.true(plan_launch("raw", "63", "1", "auto", true).is_error())
  assert.true(plan_launch("raw", "256", "0", "auto", true).is_error())
  assert.true(plan_launch("raw", "256", "9", "auto", true).is_error())
  assert.true(plan_launch("raw", "256", "1.0", "auto", true).is_error())
  assert.true(plan_launch("raw", "64", "4", "auto", true).is_ok())
  assert.true(plan_launch("raw", "16384", "8", "auto", true).is_ok())
end test

test "require a fresh state for each lifecycle operation"
  assert.equal(next_state("prelaunch", "start").unwrap(), "running")
  assert.equal(next_state("running", "pause").unwrap(), "paused")
  assert.equal(next_state("paused", "status").unwrap(), "paused")
  assert.equal(next_state("paused", "resume").unwrap(), "running")
  assert.equal(next_state("running", "shutdown").unwrap(), "stopped")
  assert.equal(next_state("paused", "shutdown").unwrap(), "stopped")
  assert.true(next_state("paused", "pause").is_error())
  assert.true(next_state("running", "resume").is_error())
  assert.true(next_state("stopped", "start").is_error())
  assert.true(next_state("running", "human-monitor-command").is_error())
  assert.true(next_state("internal-error", "resume").is_error())
end test

# Only ISO installation can select a blank disk format. An ordinary
# machine copy always retains the original disk layout.
pub fn installation_format(media: text, requested: text) -> Result<text, text>
  if media != "iso" then return Result.Error("Only an ISO can select a new disk format.") end if
  if requested != "raw" and requested != "qcow2" then return Result.Error("Choose raw or qcow2.") end if
  return Result.Ok(requested)
end fn

test "select a blank disk format only for an ISO installation"
  assert.equal(installation_format("iso", "raw").unwrap(), "raw")
  assert.equal(installation_format("iso", "qcow2").unwrap(), "qcow2")
  assert.true(installation_format("iso", "").is_error())
  assert.true(installation_format("iso", "qcow2,backing_file=other").is_error())
  assert.true(installation_format("raw", "qcow2").is_error())
  assert.true(installation_format("qcow2", "raw").is_error())
end test

# The host measures logical capacity. No file path reaches the planner.
pub fn saved_capacity(media: text, measured: text, requested: text) -> Result<i64, text>
  let gib: i64 = 1073741824
  if media == "iso" then
    let amount = resource(requested, 8)
    if measured != "0" or amount < 1 or amount > 256 then
      return Result.Error("Choose a blank disk of 1 to 256 whole GiB.")
    end if
    return Result.Ok(amount * gib)
  end if
  if media != "raw" and media != "qcow2" then return Result.Error("Unsupported disk format.") end if
  if requested != "auto" then return Result.Error("Only a blank installation disk can be sized.") end if
  let size = resource(measured, -1)
  if size < 512 or size > 256 * gib or size % 512 != 0 then
    return Result.Error("Use a sector-aligned disk of at most 256 GiB.")
  end if
  return Result.Ok(size)
end fn

test "preserve disk capacity and bound new installation disks"
  let gib: i64 = 1073741824
  assert.equal(saved_capacity("iso", "0", "auto").unwrap(), 8 * gib)
  assert.equal(saved_capacity("iso", "0", "1").unwrap(), gib)
  assert.equal(saved_capacity("iso", "0", "32").unwrap(), 32 * gib)
  assert.equal(saved_capacity("raw", "512", "auto").unwrap(), 512)
  assert.equal(saved_capacity("qcow2", "34359738368", "auto").unwrap(), 32 * gib)
  assert.equal(saved_capacity("iso", "0", "256").unwrap(), 256 * gib)
  assert.equal(saved_capacity("qcow2", "274877906944", "auto").unwrap(), 256 * gib)
  assert.true(saved_capacity("iso", "0", "257").is_error())
  assert.true(saved_capacity("iso", "0", "0").is_error())
  assert.true(saved_capacity("iso", "0", "01").is_error())
  assert.true(saved_capacity("iso", "0", "1.5").is_error())
  assert.true(saved_capacity("raw", "1024", "1").is_error())
  assert.true(saved_capacity("raw", "513", "auto").is_error())
  assert.true(saved_capacity("qcow2", "274877907456", "auto").is_error())
  assert.true(saved_capacity("path", "512", "auto").is_error())
end test
