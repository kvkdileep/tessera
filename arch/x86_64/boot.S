/* x86_64 UEFI/LinuxBoot bare-metal startup stub for Intel Xeon & AMD EPYC OCP servers */
.section ".text.boot"
.global _start

_start:
    cli
    lea __stack_top(%rip), %rsp

    /* Zero .bss */
    lea __bss_start(%rip), %rdi
    lea __bss_end(%rip), %rcx
    sub %rdi, %rcx
    shr $3, %rcx
    xor %rax, %rax
    rep stosq

    call tessera_init_vectors
    call tessera_kernel_main

_halt:
    hlt
    jmp _halt
