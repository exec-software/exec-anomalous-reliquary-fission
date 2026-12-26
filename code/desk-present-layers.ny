# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

module fission_present

import nil.std.core
import nil.std.collections
import lambda.surface.scene
import lambda.linux.display

pub fn present_desk(output: i64, page: Scene, words: vec<text>) -> text
  # No animated overlay. Ask Lambda for a complete frame without saving a layer.
  let (issue, _) = present(output, page, words, -1)
  return issue
end fn
