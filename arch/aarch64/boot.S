/* Minimal AArch64 bare-metal startup stub for Raspberry Pi 4/5 & QEMU virt */
.section ".text.boot"
.global _start

_start:
    /* Only primary core (MPIDR_EL1 affinity 0 == 0) proceeds */
    mrs x0, mpidr_el1
    and x0, x0, #0xFF
    cbz x0, _primary_core

_halt:
    wfe
    b _halt

_primary_core:
    ldr x0, =__stack_top
    mov sp, x0

    /* Zero .bss */
    ldr x1, =__bss_start
    ldr x2, =__bss_end
_zero_bss:
    cmp x1, x2
    b.ge _enter_kernel
    str xzr, [x1], #8
    b _zero_bss

_enter_kernel:
    bl tessera_init_vectors
    bl tessera_kernel_main
    b _halt
