# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# Two independent entries for a disposable disc. Only the EFI application
# can report boot.ready. Neither guest writes to a disk or firmware store.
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
    lea detail(%rip), %rdx
    call *8(%rbx)
    mov %rbx, %rcx
    xor %edx, %edx
    call *64(%rbx)                # EnableCursor(false)
    lea message(%rip), %rsi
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
    .asciz "\n{\"schema\":1,\"event\":\"boot.ready\"}\n"
    .balign 2
heading:
    .string16 "\r\n\r\n    F I S S I O N     /     UEFI\r\n"
detail:
    .string16 "\r\n    Guest ready\r\n\r\n    The firmware loaded EFI\\BOOT\\BOOTX64.EFI.\r\n    Use Fission to end this test.\r\n"
.endif
