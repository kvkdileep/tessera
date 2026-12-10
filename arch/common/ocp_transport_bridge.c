/* Freestanding C99 bridge for OCP MCTP, PLDM, SPDM, and HPM FPGA / BBMC flows */
#include <stdint.h>

typedef struct {
    uintptr_t base;
    uint32_t size;
    uint32_t irq;
} tess_cap_t;

extern uint32_t mctp_route_eid(tess_cap_t bus, uint32_t dest_eid, uint32_t payload_len);
extern uint32_t pldm_query_sensor(tess_cap_t bus, uint32_t sensor_id, uint32_t pldm_type);
extern uint32_t spdm_verify_measurement(tess_cap_t rot, uint32_t slot_id, uint32_t observed_digest, uint32_t expected_digest);
extern uint32_t redfish_set_power_cap(tess_cap_t bus, uint32_t chassis_id, uint32_t power_watts);
extern uint32_t espi_send_bmc_oob(tess_cap_t espi, uint32_t channel, uint32_t len_bytes);
extern uint32_t fpga_read_ltpi_rail(tess_cap_t fpga, uint32_t rail_id);

uint32_t tess_ocp_attest_and_bind(
    tess_cap_t rot,
    tess_cap_t mctp,
    tess_cap_t espi,
    uint32_t target_eid,
    uint32_t slot_id,
    uint32_t observed_digest,
    uint32_t expected_digest
) {
    if (spdm_verify_measurement(rot, slot_id, observed_digest, expected_digest) != 1U) {
        return 0U; /* Strict policy: unattested peripheral denied */
    }
    if (mctp_route_eid(mctp, target_eid, 64U) != 1U) {
        return 0U;
    }
    return espi_send_bmc_oob(espi, 3U, 64U) == 64U ? 1U : 0U;
}
