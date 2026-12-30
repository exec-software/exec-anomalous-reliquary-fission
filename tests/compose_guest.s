# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# One-sector US-International witness. Read US ASCII from the BIOS, show
# the actual keys on the left and compose a small CP437 sample on the right.
# The central stripe log is also readable by typing_smoke.keystrokes.
.code16
.global _start
_start:
    cli
    xor %ax, %ax
    mov %ax, %ss
    mov $0x7c00, %sp
    mov %ax, %ds
    sti
    mov $0x13, %ax
    int $0x10
    cld
    mov $labels, %si
    mov $0x0702, %dx
    call label
    mov $0x0716, %dx
    call label
    mov $0x1016, %dx
    call label
    mov $0x1216, %dx
    call label

    # Reserve palette entry 15 for ready and 16..54 for the 39 keys.
    mov $0xa000, %ax
    mov %ax, %es
    mov $156, %di
    mov $15, %bp
    jmp stripe
read:
    xor %ah, %ah
    int $0x16
    push %ax
    mov $raw, %si
    call append
    pop %ax
    push %ax
    call compose
    pop %bx

    mov $0x3c8, %dx
    mov %bp, %ax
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
stripe:
    mov %bp, %ax
    mov $5, %dx
line:
    mov $8, %cx
    rep stosb
    add $312, %di
    dec %dx
    jnz line
    inc %bp
    cmp $55, %bp
    jb read
full:
    hlt
    jmp full

compose:
    mov $result, %si
    cmpb $0, dead
    jne pair
    mov $prefixes, %bx
prefix:
    cmp (%bx), %al
    je remember
    inc %bx
    cmp $pairs, %bx
    jb prefix
    jmp append
remember:
    mov %al, dead
    ret
pair:
    mov %al, %ah
    mov dead, %al
    movb $0, dead
    cmp $32, %ah
    je append                    # Dead key followed by space types the mark.
    mov $pairs, %bx
lookup:
    cmp (%bx), %ax
    je found
    add $3, %bx
    cmp $end_pairs, %bx
    jb lookup
    mov $'?', %al
    jmp append
found:
    mov 2(%bx), %al
append:
    mov (%si), %dx
    call draw
    inc %dl
    cmp 2(%si), %dl
    jb save
    sub $16, %dl
    inc %dh
save:
    mov %dx, (%si)
    ret

label:
    lodsb
    test %al, %al
    jz done
    call draw
    inc %dl
    jmp label
done:
    ret
draw:
    pusha
    xor %bh, %bh
    push %ax
    mov $2, %ah
    int $0x10
    pop %ax
    mov $9, %ah
    mov $15, %bl
    mov $1, %cx
    int $0x10
    popa
    ret

# Cursor column, row and exclusive wrap column.
raw:      .byte 2, 9, 18
result:   .byte 22, 9, 38
dead:     .byte 0
prefixes: .byte 39, 126, 34, 94, 96
# Dead key, base, CP437 glyph.
pairs:
    .byte 39, 'e', 0x82, 126, 'n', 0xa4, 34, 'u', 0x81
    .byte 94, 'e', 0x88, 96, 'a', 0x85
    .byte 39, 'E', 0x90, 126, 'N', 0xa5, 34, 'U', 0x9a
end_pairs:
labels:
    .asciz "BIOS keys", "Composed", "Sample target"
    .byte 0x82, 0xa4, 0x81, 0x88, 0x85, 0x90, 0xa5, 0x9a, 39, 34, 94, 0
.org 510
.word 0xaa55
