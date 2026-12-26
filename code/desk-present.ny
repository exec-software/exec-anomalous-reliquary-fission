# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_present

import nil.std.core
import nil.std.collections
import lambda.surface.scene
import lambda.linux.display

pub fn present_desk(output: i64, page: Scene, words: vec<text>) -> text
  return present(output, page, words)
end fn
