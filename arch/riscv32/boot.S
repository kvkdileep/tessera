/* Minimal RISC-V 32 bare-metal startup stub for QEMU virt / ESP32-C6 */
.section ".text.boot"
.global _start

_start:
    la sp, __stack_top
    la t1, __bss_start
    la t2, __bss_end
_zero_bss:
    bgeu t1, t2, _enter_kernel
    sw zero, 0(t1)
    addi t1, t1, 4
    j _zero_bss

_enter_kernel:
    call tessera_kernel_main

_halt:
    wfi
    j _halt
