# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# A disposable BIOS keyboard witness. INT 16h hides modifier transitions.
# Read each translated PS/2 byte from IRQ1 instead, including E0 prefixes.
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
    cli
    xor %ax, %ax
    mov %ax, %ds
    movw $keyboard, 0x24
    mov %ax, 0x26
    mov $0xa000, %ax
    mov %ax, %es
    xor %di, %di
    mov $1600, %cx
    mov $15, %al
    cld
    rep stosb
    sti
idle:
    hlt
    jmp idle

keyboard:
    pusha
    push %ds
    push %es
    xor %ax, %ax
    mov %ax, %ds
    in $0x60, %al
    mov %al, %bl
    mov row, %ax
    cmp $40, %ax
    jae done
    imul $1600, %ax, %di
    incw row
    # Same stripe encoding as typing_guest.s, with the upper byte zero.
    # Reserve palette indices 16..54. The ready stripe stays white.
    add $15, %al
    mov %al, %bh
    mov $0x3c8, %dx
    out %al, %dx
    inc %dx
    mov %bl, %al
    and $63, %al
    out %al, %dx
    mov %bl, %al
    shr $6, %al
    out %al, %dx
    mov $48, %al
    out %al, %dx
    mov $0xa000, %ax
    mov %ax, %es
    mov %bh, %al
    mov $1600, %cx
    cld
    rep stosb
done:
    mov $0x20, %al
    out %al, $0x20
    pop %es
    pop %ds
    popa
    iret
row: .word 1
.org 510
.word 0xaa55
