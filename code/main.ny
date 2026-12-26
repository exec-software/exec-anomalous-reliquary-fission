# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_cli
import fission

fn main() -> i32
  println("Fission: " + host_status())
  return 0
end fn
