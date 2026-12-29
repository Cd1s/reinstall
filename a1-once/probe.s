// AArch64 UEFI. Stack-only state except for a temporary memory map pool.
// Return EFI_ABORTED so EDK2 continues BootOrder instead of opening its menu.
.text
.p2align 2
.globl efi_main
efi_main:
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    sub sp, sp, #640
    cbz x1, .Lexit
    str x1, [sp, #0]
    mrs x4, CurrentEL
    ubfx x4, x4, #2, #2
    mrs x5, CNTFRQ_EL0
    mrs x6, MPIDR_EL1
    mrs x7, ID_AA64MMFR0_EL1
    stp x4, x5, [sp, #16]
    stp x6, x7, [sp, #32]
    stp xzr, xzr, [sp, #48]
    // Snapshot the largest 16KiB-aligned span inside one conventional region.
    ldr x8, [x1, #96]
    cbz x8, .Lsave
    str x8, [sp, #8]
    ldr x9, [x8, #64]
    mov x0, #2
    mov x1, #65536
    add x2, sp, #64
    blr x9
    cbnz x0, .Lsave
    ldr x8, [sp, #8]
    ldr x9, [x8, #56]
    mov x10, #65536
    str x10, [sp, #72]
    add x0, sp, #72
    ldr x1, [sp, #64]
    add x2, sp, #80
    add x3, sp, #88
    add x4, sp, #96
    blr x9
    cbnz x0, .Lfree
    ldp x5, x6, [sp, #64]
    ldr x7, [sp, #88]
    cmp x6, #65536
    b.hi .Lfree
    cmp x7, #40
    b.lo .Lfree
.Lmap:
    cmp x6, x7
    b.lo .Lfree
    ldr w8, [x5]
    cmp w8, #7
    b.ne .Lskip
    ldr x8, [x5, #8]
    ldr x9, [x5, #24]
    lsr x10, x9, #52
    cbnz x10, .Lskip
    adds x9, x8, x9, lsl #12
    b.cs .Lskip
    mov x10, #16383
    adds x8, x8, x10
    b.cs .Lskip
    bic x8, x8, x10
    bic x9, x9, x10
    subs x9, x9, x8
    b.ls .Lskip
    ldr x10, [sp, #56]
    cmp x9, x10
    b.ls .Lskip
    stp x8, x9, [sp, #48]
.Lskip:
    add x5, x5, x7
    sub x6, x6, x7
    b .Lmap
.Lfree:
    ldr x8, [sp, #8]
    ldr x9, [x8, #72]
    ldr x0, [sp, #64]
    blr x9
.Lsave:
    // Volatile BS|RT, no NON_VOLATILE. Available to Linux on this boot only.
    ldr x8, [sp]
    ldr x8, [x8, #88]
    cbz x8, .Lconsole
    ldr x9, [x8, #88]
    cbz x9, .Lconsole
    adr x0, .Lname
    adr x1, .Lguid
    mov x2, #6
    mov x3, #48
    add x4, sp, #16
    blr x9
.Lconsole:
    ldr x8, [sp]
    ldr x0, [x8, #64]
    cbz x0, .Lexit
    ldr x9, [x0, #8]
    cbz x9, .Lexit
    add x1, sp, #128
    mov x2, x1
    adr x3, .Lformat
    add x5, sp, #16
.Lnext:
    ldrb w10, [x3], #1
    cmp w10, #37
    b.eq .Lhex
    strh w10, [x2], #2
    cbnz w10, .Lnext
    blr x9
    b .Lexit
.Lhex:
    ldr x4, [x5], #8
    mov w11, #16
.Ldigit:
    ror x4, x4, #60
    and w12, w4, #15
    add w13, w12, #48
    add w14, w12, #55
    cmp w12, #10
    csel w13, w13, w14, lo
    strh w13, [x2], #2
    subs w11, w11, #1
    b.ne .Ldigit
    b .Lnext
.Lexit:
    mov x0, #1
    lsl x0, x0, #63
    add x0, x0, #21
    mov sp, x29
    ldp x29, x30, [sp], #16
    ret
.Lformat:
    .asciz "A1 EFI probe v2\r\nEL=% Hz=% MPIDR=% MMFR0=%\r\nBase=% Bytes=%\r\n"
.balign 4
.Lguid:
    .long 0x96034eca
    .short 0x31ab,0x4c91
    .byte 0xbf,0x5a,0xe8,0xa9,0x39,0x03,0xb2,0xd1
.Lname:
    .short 65,49,80,114,111,98,101,50,0
