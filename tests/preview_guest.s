# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# BIOS VGA mode 13h. Four 320 x 50 bands with a private palette. The first
# three stay red, green and blue. The last encodes 12 bits of the BIOS tick
# counter so an explicit refresh is observable without touching the disk.
# A patch above the first band's sample point records keys seen by the BIOS.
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

    # Center a 32 x 12 patch at (160, 12) using palette entry 5.
    mov $2064, %di
    mov $12, %bx
patch:
    mov $32, %cx
    rep stosb
    add $288, %di
    dec %bx
    jnz patch

    mov $0x3c8, %dx
    mov $1, %al
    out %al, %dx
    inc %dx
    mov $palette, %si
    mov $15, %cx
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

    # Read through BIOS INT 16h. The six-bit DAC channels of entry 5
    # carry the low and high scan-code bits and the number of presses.
    mov $1, %ah
    int $0x16
    jz tick
    xor %ah, %ah
    int $0x16
    mov %ah, %bl
    incb presses
    mov $0x3c8, %dx
    mov $5, %al
    out %al, %dx
    inc %dx
    mov %bl, %al
    and $63, %al
    out %al, %dx
    shr $6, %bl
    mov %bl, %al
    out %al, %dx
    mov presses, %al
    out %al, %dx
    jmp tick

palette:
    .byte 63, 0, 0, 0, 63, 0, 0, 0, 63
    .byte 0, 63, 0, 0, 0, 0
presses:
    .byte 0
.org 510
.word 0xaa55
