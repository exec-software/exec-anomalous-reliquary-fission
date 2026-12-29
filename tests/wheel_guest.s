# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# PS/2 IntelliMouse witness. Boot the first track, enable wheel packets
# and draw only what the guest actually reads from its mouse controller.
.code16
.global _start
_start:
    cli
    xor %ax, %ax
    mov %ax, %ss
    mov $0x7c00, %sp
    mov %ax, %ds
    mov %ax, %es
    sti
    mov $0x0203, %ax
    mov $0x7e00, %bx
    mov $2, %cx
    xor %dh, %dh
    int $0x13
    jc failed
    mov $0x13, %ax
    int $0x10
    # Use the BIOS 8x8 font to draw labels on a colored background.
    mov $0x1130, %ax
    mov $0x0300, %bx
    int $0x10
    mov %bp, font
    push %es
    pop %fs
    cld
    cli

    # Turn off the keyboard, enable the auxiliary port and poll it with
    # IRQ12 disabled. The BIOS three-byte callback cannot carry a wheel.
    mov $0xad, %al
    call control
    mov $0xa8, %al
    call control
    mov $0x20, %al
    call control
    call read_byte
    and $0xdd, %al
    push %ax
    mov $0x60, %al
    call control
    pop %ax
    call write_byte

    # The three sample rates select the four-byte IntelliMouse protocol.
    mov $commands, %si
command:
    lodsb
    call mouse
    cmp $commands_end, %si
    jb command
    call read_byte
    cmp $3, %al
    jne failed
    mov $0xf4, %al
    call mouse
    mov $0x3c8, %dx
    mov $16, %al
    out %al, %dx
    inc %dx
    mov $palette, %si
    mov $(palette_end - palette), %cx
    rep outsb
    call paint
idle:
    # The BIOS timer wakes the CPU. Drain all waiting packets each time.
    sti
    hlt
    cli
poll:
    in $0x64, %al
    and $0x21, %al
    cmp $0x21, %al
    jne idle
    call read_byte
    test $8, %al
    jz poll
    and $1, %al
    mov %al, %bl
    call read_byte
    mov %al, %bh
    call read_byte
    or %al, %bh
    # A full drag must fit in four packets even when we only poll on
    # timer ticks. Count both edges and motion strictly between them.
    cmp left_held, %bl
    je unchanged
    mov %bl, left_held
    test %bl, %bl
    jz released
    incb presses
    jmp wheel
released:
    incb releases
    jmp wheel
unchanged:
    test %bl, %bl
    jz wheel
    test %bh, %bh
    jz wheel
    incb dragged
wheel:
    call read_byte
    test %al, %al
    jz update
    cbw
    add %ax, row
    test %ax, %ax
    js up
    add %ax, down_count
    cmpw $31, row
    jle update
    movw $31, row
    jmp update
up:
    sub %ax, up_count
    cmpw $1, row
    jge update
    movw $1, row
update:
    call paint
    jmp poll

mouse:
    push %ax
    mov $0xd4, %al
    call control
    pop %ax
    call write_byte
    call read_byte
    cmp $0xfa, %al
    jne failed
    ret

control:
    call writable
    out %al, $0x64
    ret
write_byte:
    call writable
    out %al, $0x60
    ret
writable:
    push %ax
    mov $0xffff, %cx
1:
    in $0x64, %al
    test $2, %al
    loopnz 1b
    pop %ax
    jnz failed
    ret
read_byte:
    mov $0xffff, %cx
1:
    in $0x64, %al
    test $1, %al
    loopz 1b
    jz failed
    in $0x60, %al
    ret
failed:
    cli
    hlt
    jmp failed

commands: .byte 0xf6, 0xf3, 200, 0xf3, 100, 0xf3, 80, 0xf2
commands_end:
up_count: .word 0
down_count: .word 0
row: .word 16
left_held: .byte 0
presses: .byte 0
dragged: .byte 0
releases: .byte 0
font: .word 0
palette:
    # Midnight, panel, paper, mist, tangerine, divider, mint.
    .byte 3, 6, 10, 5, 10, 15, 59, 62, 62, 33, 43, 51
    .byte 63, 35, 12, 10, 18, 24, 22, 56, 48
palette_end:

# Render a zero-terminated label at ES:DI using foreground index BL.
label:
    pusha
glyph:
    lodsb
    test %al, %al
    jz done
    xor %ah, %ah
    shl $3, %ax
    add font, %ax
    mov %ax, %bp
    push %di
    mov $8, %dx
scanline:
    mov %fs:(%bp), %al
    inc %bp
    mov $8, %cx
bit:
    shl %al
    jnc skip
    mov %bl, %es:(%di)
skip:
    inc %di
    loop bit
    add $312, %di
    dec %dx
    jnz scanline
    pop %di
    add $8, %di
    jmp glyph
done:
    popa
    ret

# Display the low twelve bits that the test also reads from the DAC.
number:
    pusha
    and $4095, %ax
    mov $10, %bp
    mov $(digits + 3), %si
    mov $4, %cx
1:
    xor %dx, %dx
    div %bp
    add $48, %dl
    mov %dl, (%si)
    dec %si
    loop 1b
    popa
    jmp label
digits: .asciz "0000"

# Fill a rectangle at ES:DI. CX is width and DX is height.
fill:
    push %cx
    push %di
    rep stosb
    pop %di
    pop %cx
    add $320, %di
    dec %dx
    jnz fill
    ret

.org 510
.word 0xaa55

# Compose off screen so the reader cannot observe a half-drawn list.
paint:
    mov $0x7000, %ax
    mov %ax, %es
    mov $0x1010, %ax
    xor %di, %di
    mov $32000, %cx
    rep stosw

    mov $18, %bl
    mov $(11 * 320 + 16), %di
    mov $title, %si
    call label
    mov $19, %bl
    mov $(11 * 320 + 88), %di
    mov $subtitle, %si
    call label
    mov $22, %bl
    mov $(11 * 320 + 232), %di
    mov $device, %si
    call label
    mov $(28 * 320 + 16), %di
    mov $21, %al
    mov $288, %cx
    rep stosb

    mov $(37 * 320 + 16), %di
    mov $17, %al
    mov $188, %cx
    mov $121, %dx
    call fill
    mov $(87 * 320 + 16), %di
    mov $20, %al
    mov $188, %cx
    mov $21, %dx
    call fill

    mov $-2, %cx
    mov $(49 * 320 + 26), %di
item:
    mov row, %ax
    add %cx, %ax
    cmp $1, %ax
    jl next
    cmp $31, %ax
    jg next
    mov $19, %bl
    test %cx, %cx
    jnz print_item
    mov $16, %bl
print_item:
    mov $(digits + 2), %si
    call number
    dec %ax
    shl $4, %ax
    add $names, %ax
    mov %ax, %si
    add $36, %di
    call label
    sub $36, %di
next:
    add $(22 * 320), %di
    inc %cx
    cmp $3, %cx
    jl item

    mov $19, %bl
    mov $(45 * 320 + 222), %di
    mov $up_label, %si
    call label
    mov $(89 * 320 + 222), %di
    mov $down_label, %si
    call label
    mov $(125 * 320 + 222), %di
    mov $21, %al
    mov $82, %cx
    rep stosb
    mov $18, %bl
    mov $(61 * 320 + 222), %di
    mov up_count, %ax
    mov $digits, %si
    call number
    mov $(105 * 320 + 222), %di
    mov down_count, %ax
    call number
    mov $20, %bl
    mov $(139 * 320 + 222), %di
    mov row, %ax
    mov $(digits + 2), %si
    call number
    mov $19, %bl
    add $24, %di
    mov $total, %si
    call label
    mov $(169 * 320 + 16), %di
    mov $guide, %si
    call label

    # Publish up and down counts as twelve-bit VGA DAC values, then
    # the current selection and device ID. Read at y=192, x=96,160,224.
    mov $0x3c8, %dx
    mov $32, %al
    out %al, %dx
    inc %dx
    mov $up_count, %si
    mov $48, %bl
channel:
    lodsw
    out %al, %dx
    shr $6, %ax
    out %al, %dx
    mov %bl, %al
    out %al, %dx
    inc %bl
    cmp $50, %bl
    jb channel
    mov row, %al
    out %al, %dx
    mov $3, %al
    out %al, %dx
    mov $50, %al
    out %al, %dx
    # Fourth swatch at x=288 shows presses, held movement and releases.
    mov $presses, %si
    mov $3, %cx
    rep outsb
    mov $(188 * 320 + 80), %di
    mov $8, %bp
1:
    mov $32, %al
2:
    mov $32, %cx
    rep stosb
    add $32, %di
    inc %al
    cmp $36, %al
    jb 2b
    add $64, %di
    dec %bp
    jnz 1b
    push %ds
    push %es
    pop %ds
    mov $0xa000, %ax
    mov %ax, %es
    xor %si, %si
    xor %di, %di
    mov $32000, %cx
    rep movsw
    pop %ds
    ret

title: .asciz "FISSION"
subtitle: .asciz "/  WHEEL TEST"
device: .asciz "PS/2   03"
up_label: .asciz "WHEEL UP"
down_label: .asciz "WHEEL DOWN"
total: .asciz "/ 31"
guide: .asciz "Scroll to select a constellation."

# Each entry occupies one 16-byte slot.
.balign 16
names:
.macro entry name
    .asciz "\name"
    .balign 16
.endm
    entry Andromeda
    entry Aquarius
    entry Aquila
    entry Aries
    entry Auriga
    entry Cancer
    entry Capricornus
    entry Carina
    entry Cassiopeia
    entry Centaurus
    entry Cepheus
    entry Cygnus
    entry Draco
    entry Gemini
    entry Leo
    entry Lyra
    entry Orion
    entry Pegasus
    entry Perseus
    entry Phoenix
    entry Pisces
    entry Puppis
    entry Sagitta
    entry Sagittarius
    entry Scorpius
    entry Serpens
    entry Taurus
    entry Tucana
    entry Vela
    entry Virgo
    entry Volans
.org 2048
