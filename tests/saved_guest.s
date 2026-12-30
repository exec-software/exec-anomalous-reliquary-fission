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
.ifdef REVIEW_DISK
    # Let the desktop test observe each running session before the guest
    # shuts itself down. A disk boot must first match both installed sectors.
    cmp $installed, %si
    je wait_enter
    cmp $restored, %si
    jne done
    mov $0x0301, %ax
    mov $0x7c00, %bx
    mov $3, %cx
    mov $0x80, %dx
    int $0x13
    jc done
wait_enter:
    xor %ah, %ah
    int $0x16
    cmp $13, %al
    jne wait_enter
    # The VirtIO profile uses pc with PIIX4 PMBASE at PCI 00:01.3.
    mov $0xcf8, %dx
    mov $0x80000b40, %eax
    outl %eax, %dx
    mov $0xcfc, %dx
    inw %dx, %ax
    and $0xffc0, %ax
    jz done
    mov %ax, %dx
    add $4, %dx
    mov $0x2000, %ax
    outw %ax, %dx
.else
.ifndef WAIT_POWER
    # Show the stage in the guest console too. A successful disk boot
    # must have read the matching second sector before displaying it.
    push %si
    mov $3, %ax
    int $0x10
    mov $0x0100, %ax
    mov $0x2000, %cx
    int $0x10
    mov $0x1301, %ax
    mov $11, %bx
    mov $install_label-heading, %cx
    mov $0x0305, %dx
    mov $heading, %bp
    int $0x10
    pop %si
    push %si
    mov $install_label, %bp
    mov $disk_label-install_label, %cx
    cmp $installed, %si
    je show
    mov $disk_label, %bp
    mov $save_label-disk_label, %cx
    cmp $restored, %si
    je show
    mov $save_label, %bp
    mov $end_label-save_label, %cx
show:
    mov $0x1301, %ax
    mov $15, %bx
    mov $0x0605, %dx
    int $0x10
    pop %si
.endif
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
.ifndef WAIT_POWER
heading:       .ascii "F I S S I O N    /    DISK TEST"
install_label: .ascii "Installed. Boot again without the ISO."
disk_label:    .ascii "Booted from disk. Both test sectors match."
save_label:    .ascii "Saved a test sector."
end_label:
.endif
.org 510
.word 0xaa55
