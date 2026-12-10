/* Freestanding zero-alloc Ethernet/HTTP bridge to Tessera OS Agent */
#include <stdint.h>
#include <stdbool.h>

typedef struct {
    uintptr_t base;
    uint32_t size;
    uint32_t irq;
} tess_cap_t;

extern uint32_t net_handle_ethertype(tess_cap_t net, uint32_t ethertype, uint32_t frame_len);
extern uint32_t net_http_job_authorized(uint64_t session_caps, uint64_t req_mask, uint32_t content_len);
extern uint32_t authorize_agent_job(tess_cap_t bus, uint64_t session_caps, uint64_t req_cap_mask);

static bool bytes_start_with(const uint8_t *buf, uint32_t len, const char *prefix) {
    uint32_t i = 0U;
    while (prefix[i] != '\0') {
        if (i >= len || buf[i] != (uint8_t)prefix[i]) {
            return false;
        }
        i++;
    }
    return true;
}

uint32_t tess_net_process_frame(
    tess_cap_t net,
    tess_cap_t bus,
    const uint8_t *frame,
    uint32_t frame_len,
    uint64_t session_caps,
    uint64_t req_mask
) {
    if (frame_len < 14U || frame_len > 1518U) {
        return 400U;
    }
    uint32_t ethertype = ((uint32_t)frame[12] << 8U) | (uint32_t)frame[13];
    uint32_t kind = net_handle_ethertype(net, ethertype, frame_len);
    if (kind == 1U) {
        return 202U; /* ARP handled */
    }
    if (kind != 2U || frame_len <= 14U) {
        return 400U;
    }

    const uint8_t *payload = frame + 14U;
    uint32_t payload_len = frame_len - 14U;
    if (!bytes_start_with(payload, payload_len, "POST /v1/agent/job")) {
        return 404U;
    }

    uint32_t http_status = net_http_job_authorized(session_caps, req_mask, payload_len);
    if (http_status != 200U) {
        return http_status;
    }
    if (authorize_agent_job(bus, session_caps, req_mask) != 1U) {
        return 403U;
    }
    return 200U;
}
