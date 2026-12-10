/* x86_64 interrupt/exception stub calling Tessera IRQ dispatcher */
.section ".text"
.global tessera_init_vectors
.global tessera_x86_irq_entry

.balign 16
tessera_x86_irq_entry:
    push %rax
    push %rcx
    push %rdx
    push %rdi
    push %rsi
    mov $1, %rdi
    call tessera_irq_dispatch
    pop %rsi
    pop %rdi
    pop %rdx
    pop %rcx
    pop %rax
    iretq

tessera_init_vectors:
    ret
