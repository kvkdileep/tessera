/* RISC-V 32 machine trap vector stub */
.section ".text"
.global tessera_trap_vector
.global tessera_init_vectors

.balign 4
tessera_trap_vector:
    addi sp, sp, -32
    sw ra, 0(sp)
    sw a0, 4(sp)
    csrr a0, mcause
    call tessera_irq_dispatch
    lw a0, 4(sp)
    lw ra, 0(sp)
    addi sp, sp, 32
    mret

tessera_init_vectors:
    la t0, tessera_trap_vector
    csrw mtvec, t0
    ret
