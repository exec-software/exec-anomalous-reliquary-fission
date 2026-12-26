# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# A disposable BIOS guest. Write the boot sector to sector two and report
# success on COM1 only after the BIOS acknowledges the write. The test
# verifies that the backing image still contains zeroes in sector two.
.code16
.global _start
_start:
    cli
    xor %ax, %ax
    mov %ax, %ss
    mov $0x7c00, %sp
    mov %ax, %ds
    mov %ax, %es
    cld
    sti
    mov $0x0301, %ax
    mov $0x7c00, %bx
    mov $0x0002, %cx
    xor %dh, %dh
    int $0x13
    jc done
    mov $message, %si
    mov $0x3f8, %dx
send:
    lodsb
    test %al, %al
    jz done
    out %al, %dx
    jmp send
done:
    cli
    hlt
    jmp done
message:
    .asciz "{\"schema\":1,\"event\":\"fixture.written\"}\n"
.org 510
.word 0xaa55
