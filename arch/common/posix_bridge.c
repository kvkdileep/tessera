/* Freestanding POSIX / Linux ABI syscall dispatcher mapped to Tessera capabilities */
#include <stdint.h>

typedef struct {
    uintptr_t base;
    uint32_t size;
    uint32_t irq;
} tess_cap_t;

extern uint32_t sys_getpid(tess_cap_t bus, uint32_t pid);
extern uint32_t sys_read_fd(tess_cap_t bus, uint32_t fd, uint32_t count, uint64_t cap_mask);
extern uint32_t sys_write_fd(tess_cap_t bus, uint32_t fd, uint32_t count, uint64_t cap_mask);
extern uint32_t sys_socket_open(tess_cap_t bus, uint32_t domain, uint64_t cap_mask);

int64_t tess_posix_syscall(
    tess_cap_t bus,
    uint32_t nr,
    uint32_t arg0,
    uint32_t arg1,
    uint64_t cap_mask
) {
    switch (nr) {
        case 63U: /* SYS_read */
            return (int64_t)sys_read_fd(bus, arg0, arg1, cap_mask);
        case 64U: /* SYS_write */
            return (int64_t)sys_write_fd(bus, arg0, arg1, cap_mask);
        case 172U: /* SYS_getpid */
            return (int64_t)sys_getpid(bus, arg0 == 0U ? 1U : arg0);
        case 198U: /* SYS_socket */
            return (int64_t)sys_socket_open(bus, arg0, cap_mask);
        default:
            return -38; /* -ENOSYS */
    }
}
