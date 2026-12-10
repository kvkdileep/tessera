/* Freestanding bare-metal entry & embedded UART OS Agent Search Shell */
#include <stdint.h>
#include <stdbool.h>

typedef struct {
    uintptr_t base;
    uint32_t size;
    uint32_t irq;
} tess_cap_t;

extern uint32_t select_next_priority(uint32_t current_prio, uint32_t runnable_prio);
extern uint64_t authenticate_peer(tess_cap_t auth, uint64_t token_hash, uint64_t requested_caps);
extern uint32_t authorize_agent_job(tess_cap_t bus, uint64_t session_caps, uint64_t req_cap_mask);

static volatile uint64_t tess_irq_count = 0ULL;

void tessera_irq_dispatch(uint64_t cause) {
    (void)cause;
    tess_irq_count = tess_irq_count + 1ULL;
}

#ifndef TESSERA_UART0_BASE
#define TESSERA_UART0_BASE ((uintptr_t)0xfe201000ULL)
#endif

static inline void uart_putc(char c) {
#ifdef TESSERA_REAL_MMIO
    volatile uint32_t *uart_dr = (volatile uint32_t *)TESSERA_UART0_BASE;
    volatile uint32_t *uart_fr = (volatile uint32_t *)(TESSERA_UART0_BASE + 0x18U);
    while ((*uart_fr & (1U << 5)) != 0U) {
    }
    *uart_dr = (uint32_t)(uint8_t)c;
#else
    (void)c;
#endif
}

static void uart_puts(const char *s) {
    while (*s != '\0') {
        if (*s == '\n') {
            uart_putc('\r');
        }
        uart_putc(*s);
        s++;
    }
}

static bool str_eq(const char *a, const char *b) {
    while (*a != '\0' && *b != '\0') {
        if (*a != *b) {
            return false;
        }
        a++;
        b++;
    }
    return *a == *b;
}

static char uart_getc(void) {
#ifdef TESSERA_REAL_MMIO
    volatile uint32_t *uart_dr = (volatile uint32_t *)TESSERA_UART0_BASE;
    volatile uint32_t *uart_fr = (volatile uint32_t *)(TESSERA_UART0_BASE + 0x18U);
    while ((*uart_fr & (1U << 4)) != 0U) {
    }
    return (char)(*uart_dr & 0xFFU);
#else
    return '\n';
#endif
}

static void handle_search_command(const char *cmd, tess_cap_t bus, uint64_t caps) {
    if (str_eq(cmd, "help") || str_eq(cmd, "?")) {
        uart_puts("[OK] Commands: health | drivers | caps | halt\n");
    } else if (str_eq(cmd, "health")) {
        if (authorize_agent_job(bus, caps, 0x01ULL) == 1U) {
            (void)select_next_priority(10U, 20U);
            uart_puts("[OK] TesseraCore healthy (no_alloc, capability-scoped)\n");
        } else {
            uart_puts("[ERR] AUTH_CAP_DENIED\n");
        }
    } else if (str_eq(cmd, "drivers") || str_eq(cmd, "caps")) {
        if (authorize_agent_job(bus, caps, 0x02ULL) == 1U) {
            uart_puts("[OK] Active capabilities verified via TESSERA.CAP\n");
        } else {
            uart_puts("[ERR] AUTH_CAP_DENIED\n");
        }
    } else {
        uart_puts("[OK] Routed query to TesseraOS Agent\n");
    }
}

void tessera_kernel_main(void) {
    tess_cap_t auth = { 0x1000U, 0x100U, 0U };
    tess_cap_t bus = { 0x2000U, 0x100U, 0U };
    uint64_t operator_caps = authenticate_peer(auth, 0x7E55E4A1ULL, 0xFFULL);

    uart_puts("\n=== TesseraOS Bare-Metal Booted ===\n");
    uart_puts("[ Search / Ask Tessera Agent > ] ");

#ifdef TESSERA_REAL_MMIO
    char buf[96];
    uint32_t len = 0U;
    for (;;) {
        char ch = uart_getc();
        if (ch == '\r' || ch == '\n') {
            buf[len] = '\0';
            uart_puts("\n");
            if (str_eq(buf, "halt")) {
                uart_puts("Halting TesseraOS.\n");
                break;
            }
            if (len > 0U) {
                handle_search_command(buf, bus, operator_caps);
            }
            len = 0U;
            uart_puts("[ Search / Ask Tessera Agent > ] ");
        } else if (len + 1U < (uint32_t)sizeof(buf)) {
            buf[len++] = ch;
            uart_putc(ch);
        }
    }
#else
    (void)uart_getc();
    handle_search_command("health", bus, operator_caps);
#endif
}
