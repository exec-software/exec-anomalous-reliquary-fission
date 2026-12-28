# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# A BIOS keyboard witness. Paint a white ready stripe, then a five-pixel
# stripe for each INT 16h result. Even Backspace and Enter leave a record.
.code16
.global _start
_start:
    cli
    xor %ax, %ax
    mov %ax, %ss
    mov $0x7c00, %sp
    sti
    mov $0x13, %ax
    int $0x10
    mov $0xa000, %ax
    mov %ax, %es
    xor %di, %di
    mov $1, %bp
    mov $0xffff, %ax
paint:
    # The three 6-bit DAC channels encode the ASCII and scan code pair
    # from AX. Mark used stripes with the two spare bits in blue.
    mov %ax, %bx
    mov $0x3c8, %dx
    mov %bp, %ax
    out %al, %dx
    inc %dx
    mov %bl, %al
    and $63, %al
    out %al, %dx
    shr $6, %bx
    mov %bl, %al
    and $63, %al
    out %al, %dx
    shr $6, %bx
    mov %bl, %al
    or $48, %al
    out %al, %dx
    mov %bp, %ax
    mov $1600, %cx
    cld
    rep stosb
    inc %bp
    cmp $40, %bp
    ja full
    xor %ah, %ah
    int $0x16
    jmp paint
full:
    hlt
    jmp full
.org 510
.word 0xaa55
