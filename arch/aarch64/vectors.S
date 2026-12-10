/* AArch64 EL1 exception & IRQ vector table (2 KiB aligned for VBAR_EL1) */
.section ".text"
.global tessera_vectors
.global tessera_init_vectors

.macro SAVE_REGS
    sub sp, sp, #128
    stp x0, x1, [sp, #0]
    stp x2, x3, [sp, #16]
    stp x4, x5, [sp, #32]
    stp x6, x7, [sp, #48]
    stp x8, x9, [sp, #64]
    stp x29, x30, [sp, #80]
.endm

.macro RESTORE_REGS
    ldp x29, x30, [sp, #80]
    ldp x8, x9, [sp, #64]
    ldp x6, x7, [sp, #48]
    ldp x4, x5, [sp, #32]
    ldp x2, x3, [sp, #16]
    ldp x0, x1, [sp, #0]
    add sp, sp, #128
.endm

.balign 2048
tessera_vectors:
    /* Current EL with SP0 */
    b _exc_sync
    .balign 128
    b _exc_irq
    .balign 128
    b _exc_fiq
    .balign 128
    b _exc_serror
    /* Current EL with SPx */
    .balign 128
    b _exc_sync
    .balign 128
    b _exc_irq
    .balign 128
    b _exc_fiq
    .balign 128
    b _exc_serror
    /* Lower EL AArch64 */
    .balign 128
    b _exc_sync
    .balign 128
    b _exc_irq
    .balign 128
    b _exc_fiq
    .balign 128
    b _exc_serror
    /* Lower EL AArch32 */
    .balign 128
    b _exc_sync
    .balign 128
    b _exc_irq
    .balign 128
    b _exc_fiq
    .balign 128
    b _exc_serror

_exc_sync:
    SAVE_REGS
    mov x0, #0
    bl tessera_irq_dispatch
    RESTORE_REGS
    eret

_exc_irq:
    SAVE_REGS
    mov x0, #1
    bl tessera_irq_dispatch
    RESTORE_REGS
    eret

_exc_fiq:
    SAVE_REGS
    mov x0, #2
    bl tessera_irq_dispatch
    RESTORE_REGS
    eret

_exc_serror:
    SAVE_REGS
    mov x0, #3
    bl tessera_irq_dispatch
    RESTORE_REGS
    eret

tessera_init_vectors:
    adr x0, tessera_vectors
    msr vbar_el1, x0
    isb
    ret
