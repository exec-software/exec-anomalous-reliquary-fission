# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# BIOS VGA mode 13h. Four 320 x 50 bands with a private palette. The first
# three stay red, green and blue. The last encodes 12 bits of the BIOS tick
# counter so an explicit refresh is observable without touching the disk.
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
    xor %ax, %ax
    mov %ax, %ds
    cld
    mov $0xa000, %ax
    mov %ax, %es
    xor %di, %di
    mov $1, %al
band:
    mov $16000, %cx
    rep stosb
    inc %al
    cmp $5, %al
    jne band

    mov $0x3c8, %dx
    mov $1, %al
    out %al, %dx
    inc %dx
    mov $palette, %si
    mov $9, %cx
    rep outsb
tick:
    hlt
    mov 0x046c, %bx
    mov $0x3c8, %dx
    mov $4, %al
    out %al, %dx
    inc %dx
    mov %bl, %al
    and $63, %al
    out %al, %dx
    mov $63, %al
    out %al, %dx
    shr $6, %bx
    mov %bl, %al
    and $63, %al
    out %al, %dx
    jmp tick

palette:
    .byte 63, 0, 0, 0, 63, 0, 0, 0, 63
.org 510
.word 0xaa55
