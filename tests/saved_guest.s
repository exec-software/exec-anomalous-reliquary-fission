# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
# SPDX-License-Identifier: MIT

# One-sector BIOS fixture for a private test disk. On an optical boot,
# install this sector onto a blank hard disk. On a hard-disk boot, compare
# sector two to the boot code before attempting any write.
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
    cmp $0x80, %dl
    je hard_disk
    cmp $0xe0, %dl
    jb done

    # Install only on a drive with two empty sectors.
    mov $0x0202, %ax
    mov $0x8000, %bx
    mov $1, %cx
    mov $0x80, %dx
    int $0x13
    jc done
    mov $0x8000, %di
    xor %ax, %ax
    mov $512, %cx
    repe scasw
    jne done
    mov $0x0301, %ax
    mov $0x7c00, %bx
    mov $1, %cx
    mov $0x80, %dx
    int $0x13
    jc done
    mov $installed, %si
    jmp save

hard_disk:
    mov $0x0201, %ax
    mov $0x8000, %bx
    mov $2, %cx
    mov $0x80, %dx
    int $0x13
    jc done
    mov $0x7c00, %si
    mov $0x8000, %di
    mov $256, %cx
    repe cmpsw
    mov $restored, %si
    je report
    mov $0x8000, %di
    xor %ax, %ax
    mov $256, %cx
    repe scasw
    jne done
    mov $saved, %si
save:
    push %si
    mov $0x0301, %ax
    mov $0x7c00, %bx
    mov $2, %cx
    mov $0x80, %dx
    int $0x13
    pop %si
    jc done
report:
.ifdef WAIT_POWER
    # Q35 exposes its ICH9 PMBASE at PCI 00:1f.0 offset 0x40.
    # Clear and enable the ACPI power button before announcing readiness.
    mov $0xcf8, %dx
    mov $0x8000f840, %eax
    outl %eax, %dx
    mov $0xcfc, %dx
    inw %dx, %ax
    and $0xff80, %ax
    jz done
    mov %ax, %bp
    mov %bp, %dx
    mov $0x100, %ax
    outw %ax, %dx
    add $2, %dx
    outw %ax, %dx
.endif
    mov $0x3f8, %dx
send:
    lodsb
    test %al, %al
    jz reported
    out %al, %dx
    jmp send
reported:
.ifdef WAIT_POWER
    # Only a real button event can cause this third-sector write. A host
    # quit or SIGTERM cannot produce the guest's acknowledgement.
    mov %bp, %dx
wait_button:
    inw %dx, %ax
    test $0x100, %ax
    jz wait_button
    push %dx
    mov $0x0301, %ax
    mov $0x7c00, %bx
    mov $3, %cx
    mov $0x80, %dx
    int $0x13
    pop %dx
    jc done
    add $4, %dx
    mov $0x2000, %ax
    outw %ax, %dx
.endif
done:
    cli
    hlt
    jmp done
installed:
    .asciz "{\"schema\":1,\"event\":\"fixture.installed\"}\n"
saved:
    .asciz "{\"schema\":1,\"event\":\"fixture.saved\"}\n"
restored:
    .asciz "{\"schema\":1,\"event\":\"fixture.restored\"}\n"
.org 510
.word 0xaa55
