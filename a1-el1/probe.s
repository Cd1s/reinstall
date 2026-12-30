// AArch64 UEFI EL1 handoff fixture. Temporary pool + four reserved EFI pages.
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
    // Report qwords 6..13: counter delta, GIC field, allocation address,
    // allocation status, local validation, free status, serial status, count.
    stp xzr, xzr, [sp, #64]
    mov x10, #-1
    stp xzr, x10, [sp, #80]
    stp xzr, x10, [sp, #96]
    stp x10, xzr, [sp, #112]
    ldr x8, [sp]
    ldr x8, [x8, #96]
    cbz x8, .Lresult
    ldr x10, [sp, #16]
    cmp x10, #1
    b.ne .Lresult
    mrs x11, ID_AA64PFR0_EL1
    ubfx x11, x11, #24, #4
    str x11, [sp, #72]
    ldr x9, [x8, #248] // Stall(1000 us), never program any timer or interrupt
    mov x0, #1000
    isb
    mrs x10, CNTVCT_EL0
    str x10, [sp, #128]
    blr x9
    isb
    mrs x10, CNTVCT_EL0
    cbnz x0, .Lserial
    ldr x11, [sp, #128]
    sub x10, x10, x11
    str x10, [sp, #64]
    ldr x11, [sp, #24]
    movz x12, #0x7840
    movk x12, #0x17d, lsl #16
    cmp x11, x12
    b.ne .Lserial
    ldr x11, [sp, #40]
    ubfx x11, x11, #20, #4
    sub x11, x11, #1
    cmp x11, #1
    b.hi .Lserial
    // Dynamically align the base to 32 MiB, then ask EFI to reserve
    // just 16 KiB. Never touch a range on the strength of a snapshot.
    ldp x11, x12, [sp, #48]
    cbz x12, .Lserial
    adds x12, x11, x12
    b.cs .Lserial
    mov x13, #0x1ffffff
    adds x11, x11, x13
    b.cs .Lserial
    bic x11, x11, x13
    cbz x11, .Lserial
    adds x13, x11, #16384
    b.cs .Lserial
    cmp x13, x12
    b.hi .Lserial
    str x11, [sp, #80]
    ldr x8, [sp, #8]
    ldr x9, [x8, #40] // AllocateAddress, EfiLoaderData, four EFI pages
    mov x0, #2
    mov x1, #2
    mov x2, #4
    add x3, sp, #80
    blr x9
    str x0, [sp, #88]
    cbnz x0, .Lserial
    ldr x0, [sp, #80]
    mov x1, x0
    mov x2, #1024
.Lzero:
    stp xzr, xzr, [x1], #16
    subs x2, x2, #1
    b.ne .Lzero
    // Fixture uses an identity mapping and only describes its own scratch.
    // This is not a bootable kernel memory map.
    mov x1, #2
    movk x1, #2, lsl #16
    str w1, [x0]
    stp x0, x0, [x0, #8]
    mov x1, #16384
    add x2, x0, x1
    stp x1, x2, [x0, #24]
    str x1, [x0, #1144]
    add x1, x0, #4096
    str x1, [x0, #96]
    mov x2, #ADT_LEN
    str w2, [x0, #104]
    mov w3, #0x762d
    strh w3, [x0, #108]
    adr x4, .Ladt
.Lcopy:
    ldr w3, [x4], #4
    str w3, [x1], #4
    subs x2, x2, #4
    b.ne .Lcopy
    // x0 = boot_args fixture, x1..x3 = 0. Call only linked code.
    mov x1, xzr
    mov x2, xzr
    mov x3, xzr
    bl .Lentry
    str x0, [sp, #96]
    ldr x8, [sp, #8]
    ldr x9, [x8, #48]
    ldr x0, [sp, #80]
    mov x1, #4
    blr x9
    str x0, [sp, #104]
.Lserial:
    ldr x8, [sp, #8]
    ldr x9, [x8, #320]
    adr x0, .Lserialguid
    mov x1, xzr
    add x2, sp, #128
    blr x9
    str x0, [sp, #112]
    cbnz x0, .Lresult
    ldr x0, [sp, #128]
    cbz x0, .Lresult
    ldr x9, [x0, #40]
    cbz x9, .Lresult
    mov x10, #SER_LEN
    str x10, [sp, #120]
    add x1, sp, #120
    adr x2, .Lmarker
    blr x9
    str x0, [sp, #112]
.Lresult:
    // Volatile BS|RT, no NON_VOLATILE. Available to Linux on this boot only.
    ldr x8, [sp]
    ldr x8, [x8, #88]
    cbz x8, .Lconsole
    ldr x9, [x8, #88]
    cbz x9, .Lconsole
    adr x0, .Lname
    adr x1, .Lguid
    mov x2, #6
    mov x3, #112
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
.Lentry:
    mov x8, x0
    mov x0, #0
    mrs x9, CurrentEL
    cmp x9, #4
    b.ne .Ldone
    ldr w9, [x8]
    mov x10, #2
    movk x10, #2, lsl #16
    cmp x9, x10
    b.ne .Ldone
    ldr x9, [x8, #16]
    cmp x9, x8
    b.ne .Ldone
    ldr x9, [x8, #32]
    add x10, x8, #16384
    cmp x9, x10
    b.ne .Ldone
    ldr x9, [x8, #96]
    add x10, x8, #4096
    cmp x9, x10
    b.ne .Ldone
    ldr w10, [x8, #104]
    cmp w10, #ADT_LEN
    b.ne .Ldone
    adr x11, .Ladt
.Lcompare:
    ldr w12, [x9], #4
    ldr w13, [x11], #4
    cmp w12, w13
    b.ne .Ldone
    subs w10, w10, #4
    b.ne .Lcompare
    mov x0, #1
.Ldone:
    ret
.Lformat:
    .asciz "A1 EFI probe v3\r\nEL=% Hz=% MPIDR=% MMFR0=%\r\nBase=% Bytes=%\r\n"
.balign 4
.Lguid:
    .long 0x96034eca
    .short 0x31ab,0x4c91
    .byte 0xbf,0x5a,0xe8,0xa9,0x39,0x03,0xb2,0xd1
.Lname:
    .short 65,49,80,114,111,98,101,51,0

.balign 4
.Lserialguid:
    .long 0xbb25cf6f
    .short 0xf1d4,0x11d2
    .byte 0x9a,0x0c,0x00,0x90,0x27,0x3f,0xc1,0xfd
.Lmarker:
    .ascii "A1 EL1 EFI serial test\r\n"
.balign 4
.Ladt:
