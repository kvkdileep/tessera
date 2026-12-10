/* RISC-V 64 machine/supervisor trap vector stub */
.section ".text"
.global tessera_trap_vector
.global tessera_init_vectors

.balign 4
tessera_trap_vector:
    addi sp, sp, -64
    sd ra, 0(sp)
    sd a0, 8(sp)
    sd a1, 16(sp)
    csrr a0, mcause
    call tessera_irq_dispatch
    ld a1, 16(sp)
    ld a0, 8(sp)
    ld ra, 0(sp)
    addi sp, sp, 64
    mret

tessera_init_vectors:
    la t0, tessera_trap_vector
    csrw mtvec, t0
    ret
