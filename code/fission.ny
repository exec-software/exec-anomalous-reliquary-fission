# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission

# The host status is safe to query before a VM backend is connected.
pub fn host_status() -> text
  return "VM hosting is unavailable in this build."
end fn

test "the scaffold reports that hosting is unavailable"
  assert.equal(host_status(), "VM hosting is unavailable in this build.")
end test
