# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# The default BIOS and UEFI guests only report which entry booted.
# The optional VARIABLES build also checks one private OVMF variable.
.text
.global _start
_start:
.ifdef BIOS
    .code16
    cli
    xor %ax, %ax
    mov %ax, %ss
    mov $0x7c00, %sp
    mov %ax, %ds
    mov %ax, %es
    sti
    mov $3, %ax
    int $0x10
    mov $0x1301, %ax            # Write the title in cyan.
    mov $11, %bx
    mov $detail-heading, %cx
    mov $0x0204, %dx
    mov $heading, %bp
    int $0x10
    mov $0x1301, %ax
    mov $15, %bx
    mov $end_detail-detail, %cx
    mov $0x0404, %dx
    mov $detail, %bp
    int $0x10
    mov $0x0100, %ax            # Hide the cursor.
    mov $0x2000, %cx
    int $0x10
    mov $message, %si
.else
    .code64
    # UEFI x64 passes EFI_SYSTEM_TABLE in RDX. Save ConOut across calls
    # and reserve the 32-byte home area required by the firmware ABI.
    push %rbx
    sub $32, %rsp
    mov 64(%rdx), %rbx
.ifdef VARIABLES
    # RuntimeServices at EFI_SYSTEM_TABLE + 88. The x64 ABI puts argument
    # five above the home area. Use the remaining stack for the readback.
    sub $32, %rsp
    mov 88(%rdx), %r12
    xor %r13d, %r13d               # No write this boot yet.
read_marker:
    lea name(%rip), %rcx
    lea vendor(%rip), %rdx
    lea 40(%rsp), %r8              # Attributes
    movq $8, 48(%rsp)
    lea 48(%rsp), %r9              # DataSize
    lea 56(%rsp), %rax
    mov %rax, 32(%rsp)             # Data
    call *72(%r12)                 # GetVariable
    test %rax, %rax
    jz validate
    movabs $0x800000000000000e, %rcx
    cmp %rcx, %rax                 # Only EFI_NOT_FOUND permits a new marker.
    jne failed
    test %r13d, %r13d
    jnz failed
    lea name(%rip), %rcx
    lea vendor(%rip), %rdx
    mov $3, %r8d                   # Nonvolatile, boot services only.
    mov $8, %r9d
    lea marker(%rip), %rax
    mov %rax, 32(%rsp)
    call *88(%r12)                 # SetVariable
    test %rax, %rax
    jnz failed
    inc %r13d
    jmp read_marker
validate:
    cmpl $3, 40(%rsp)
    jne failed
    cmpq $8, 48(%rsp)
    jne failed
    mov marker(%rip), %rax
    cmp %rax, 56(%rsp)
    jne failed
    lea found_event(%rip), %rsi
    lea found_detail(%rip), %r14
    test %r13d, %r13d
    jz display
    lea created_event(%rip), %rsi
    lea created_detail(%rip), %r14
    jmp display
failed:
    lea failed_event(%rip), %rsi
    lea failed_detail(%rip), %r14
display:
.endif
    mov %rbx, %rcx
    mov $11, %edx
    call *40(%rbx)                # SetAttribute, bright cyan
    mov %rbx, %rcx
    call *48(%rbx)                # ClearScreen
    mov %rbx, %rcx
    lea heading(%rip), %rdx
    call *8(%rbx)                 # OutputString
    mov %rbx, %rcx
    mov $15, %edx
    call *40(%rbx)
    mov %rbx, %rcx
.ifdef VARIABLES
    mov %r14, %rdx
.else
    lea detail(%rip), %rdx
.endif
    call *8(%rbx)
    mov %rbx, %rcx
    xor %edx, %edx
    call *64(%rbx)                # EnableCursor(false)
.ifndef VARIABLES
    lea message(%rip), %rsi
.endif
.endif
    cli
    cld
    mov $0x3f8, %dx
send:
    lodsb
    test %al, %al
    jz done
    out %al, %dx
    jmp send
done:
    hlt
    jmp done
message:
.ifdef BIOS
    .asciz "\n{\"schema\":1,\"event\":\"bios.ready\"}\n"
heading:
    .ascii "F I S S I O N     /     BIOS"
detail:
    .ascii "Guest ready\r\n\r\n    The firmware loaded the x86 boot entry.\r\n    Use Fission to end this test.\r\n"
end_detail:
    .org 510
    .word 0xaa55
.else
.ifdef VARIABLES
    .balign 8
vendor:
    .long 0xc6ad313e
    .short 0x54e4, 0x4498
    .byte 0xa6, 0xcb, 0x29, 0xb8, 0x84, 0x3d, 0xce, 0x80
marker:
    .ascii "Fission!"
name:
    .string16 "FissionBootTest"
heading:
    .string16 "\r\n\r\n    F I S S I O N     /     UEFI SETTINGS\r\n"
created_detail:
    .string16 "\r\n    First boot\r\n\r\n    Saved and verified a firmware variable.\r\n    End this guest and boot the same machine again.\r\n"
found_detail:
    .string16 "\r\n    Welcome back\r\n\r\n    Found the firmware variable from an earlier boot.\r\n    The saved settings survived shutdown.\r\n"
failed_detail:
    .string16 "\r\n    Firmware variable check failed.\r\n"
created_event:
    .asciz "\n{\"schema\":1,\"event\":\"vars.created\"}\n"
found_event:
    .asciz "\n{\"schema\":1,\"event\":\"vars.found\"}\n"
failed_event:
    .asciz "\n{\"schema\":1,\"event\":\"vars.failed\"}\n"
.else
    .asciz "\n{\"schema\":1,\"event\":\"boot.ready\"}\n"
    .balign 2
heading:
    .string16 "\r\n\r\n    F I S S I O N     /     UEFI\r\n"
detail:
    .string16 "\r\n    Guest ready\r\n\r\n    The firmware loaded EFI\\BOOT\\BOOTX64.EFI.\r\n    Use Fission to end this test.\r\n"
.endif
.endif
