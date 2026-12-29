# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# A BIOS PS/2 mouse witness. Only packets from the emulated mouse can
# move the crosshair or change the left and right button counters.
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
    mov %ax, %es
    cld

    # Request three-byte packets, install the far callback and enable.
    mov $0xc205, %ax
    mov $0x0300, %bx
    int $0x15
    jc failed
    mov $0xc207, %ax
    mov $packet, %bx
    int $0x15
    jc failed
    mov $0xc200, %ax
    mov $0x0100, %bx
    int $0x15
    jnc ready
failed:
    hlt
    jmp failed

packet:
    push %bp
    mov %sp, %bp
    pusha
    push %ds
    xor %ax, %ax
    mov %ax, %ds
    # INT 15h passes status, X and Y as words on the far-call stack.
    # Y increases upward in PS/2 packets and downward on screen.
    mov 10(%bp), %al
    cbw
    add %ax, x
    mov 8(%bp), %al
    cbw
    sub %ax, y
    mov 12(%bp), %dl
    # Count movement as dragging only when the preceding packet and
    # this one both have left held. A press with a delta is too late.
    or 10(%bp), %al
    jz stationary
    mov buttons+2, %al
    and %dl, %al
    and $1, %ax
    xchg %ax, %bx
    incb motion(%bx)
stationary:
    mov $buttons, %si
    mov $2, %cx
# The previous state selects the counter. A held button in a later
# movement packet is not a second press.
edge:
    mov %dl, %al
    and $1, %al
    add $32, %al
    cmp %al, 2(%si)
    je next
    xchg %al, 2(%si)
    and $1, %ax
    mov %ax, %bx
    incb (%bx,%si)
next:
    shr %dl
    add $3, %si
    loop edge
    movb $1, dirty
    pop %ds
    popa
    pop %bp
    lret

# Print a label on the two black margins of the test area.
label:
    push %es
    push %ds
    pop %es
    mov $0x1300, %ax
    mov $18, %bx
    int $0x10
    pop %es
    ret

decimal:
    lodsb
    and $63, %al
    aam
    or $0x3030, %ax
    xchg %al, %ah
    mov %ax, (%di)
    add $2, %di
    ret

# Keep the marker visible at the edge. Preserve the raw coordinates
# for the test so clipping cannot hide an extra movement.
clamp:
    cmp %cx, %bx
    jge minimum
    mov %cx, %bx
minimum:
    cmp %dx, %bx
    jle maximum
    mov %dx, %bx
maximum:
    xchg %ax, %bx
    ret

ready:
    mov $0x3c8, %dx
    mov $16, %al
    out %al, %dx
    inc %dx
    mov $palette, %si
    mov $12, %cx
    rep outsb
    mov $heading, %bp
    mov $(counts - heading), %cx
    mov $0x0102, %dx
    call label
    mov $0xa000, %ax
    mov %ax, %es

    # Five 40 x 8 swatches centered on VGA row 192. Sample these
    # at X = 100, 140, 180, 220 and 260 in the original 320 x 200 grid.
    mov $(188 * 320 + 80), %di
    mov $8, %bp
row:
    mov $20, %al
block:
    mov $40, %cx
    rep stosb
    inc %al
    cmp $25, %al
    jb block
    add $120, %di
    dec %bp
    jnz row
draw:
    cli
    movb $0, dirty
    mov $0x1010, %ax
    mov $(20 * 320), %di
    mov $(150 * 320 / 2), %cx
    rep stosw
    # A low-contrast grid makes small movements easier to see.
    mov $(30 * 320 + 10), %di
    mov $17, %al
    mov $7, %cx
grid_row:
    mov $16, %bx
dot:
    stosb
    add $19, %di
    dec %bx
    jnz dot
    add $(19 * 320), %di
    loop grid_row
    mov x, %bx
    mov y, %ax
    mov $4, %cx
    mov $315, %dx
    call clamp
    mov $24, %cx
    mov $165, %dx
    call clamp
    imul $320, %ax, %di
    add %bx, %di
    sub $4, %di
    mov $9, %cx
    mov $19, %al
    rep stosb
    sub $(4 * 320 + 5), %di
    mov $9, %cx
vertical:
    stosb
    add $319, %di
    loop vertical
    # Six-bit DAC components encode signed 12-bit X and Y, then each
    # button's press count, release count and 32 plus its held bit.
    mov $0x3c8, %dx
    mov $20, %al
    out %al, %dx
    inc %dx
    mov $x, %si
    mov $2, %cx
axis:
    lodsw
    out %al, %dx
    shr $6, %ax
    out %al, %dx
    mov $42, %al
    out %al, %dx
    loop axis
    # The last swatch counts ordinary and dragged motion packets.
    mov $9, %cx
    rep outsb

    mov $buttons, %si
    mov $(counts + 7), %di
    mov $2, %cx
counters:
    call decimal
    inc %di
    call decimal
    inc %si
    add $15, %di
    loop counters
    mov $counts, %bp
    mov $(end - counts), %cx
    mov $0x1604, %dx
    call label
wait:
    sti
    hlt
    cmpb $0, dirty
    je wait
    jmp draw

x: .word 160
y: .word 100
buttons: .byte 0, 0, 32, 0, 0, 32
motion: .byte 0, 0, 42
dirty: .byte 0
palette:
    .byte 4, 8, 12, 8, 15, 20, 42, 53, 57, 63, 34, 12
heading:
    .ascii "FISSION  /  PS/2           DOWN / UP"
counts:
    .ascii "LEFT   00/00        RIGHT  00/00"
end:
.org 510
.word 0xaa55
