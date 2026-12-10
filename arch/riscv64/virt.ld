ENTRY(_start)

SECTIONS
{
    . = 0x80000000;
    .text : {
        KEEP(*(.text.boot))
        *(.text*)
    }
    .rodata : ALIGN(16) { *(.rodata*) }
    .data : ALIGN(16) { *(.data*) }
    .bss : ALIGN(16) {
        __bss_start = .;
        *(.bss*)
        *(COMMON)
        . = ALIGN(16);
        __bss_end = .;
    }
    . = ALIGN(16);
    . += 0x10000;
    __stack_top = .;
}
