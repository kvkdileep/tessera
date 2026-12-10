# Tessera Server-Grade OCP Architecture (Intel, AMD & ARM)

Tessera targets modular **Open Compute Project (OCP)** servers across **Intel Xeon (`x86_64`)**, **AMD EPYC (`x86_64`)**, and **ARM Neoverse / SBSA (`aarch64`)**:

- **Boards (`boards/`):** `x86_64_intel_ocp.board.json`, `x86_64_amd_ocp.board.json`, `aarch64_neoverse_ocp.board.json`
- **Images (`images/`):** `server_intel_ocp.image.json`, `server_amd_ocp.image.json`, `server_arm_ocp.image.json`
- **Sideband & Hardware Drivers (`drivers/`):**
  - `espi_kcs_bmc.tes` (eSPI / KCS host-to-BBMC OOB channel)
  - `i3c_sideband.tes` (MIPI I3C dynamic addressing & IBI across DC-SCI)
  - `hpm_fpga_ltpi.tes` (HPM FPGA/CPLD LTPI link, power rails & bitstream CRC)
  - `pcie_vdm_cxl.tes` (PCIe VDM transport & CXL telemetry)
  - `ras_telemetry.tes` (Intel MCA / AMD SMCA / ARM SBSA RAS error banks)
- **OCP Protocol Stack (`ocp/`):** `mctp.tes`, `pldm.tes`, `spdm.tes`, `redfish_bridge.tes`
- **Capability-Scoped Sub-Agents (`os_agent/ocp_subagents.py`):**
  - `bbmc-agent` (`ocp.mctp`, `ocp.pldm`, `ocp.redfish`)
  - `hpm-fpga-agent` (`ocp.fpga`, `ocp.ltpi`)
  - `attestation-agent` (`ocp.spdm` — strict attestation before peripheral bind)
  - `ras-telemetry-agent` (`ocp.ras`)

## Quick Verification
```bash
python3 tessera_cli.py build images/server_intel_ocp.image.json
python3 tessera_cli.py build images/server_amd_ocp.image.json
python3 tessera_cli.py build images/server_arm_ocp.image.json
python3 tessera_cli.py boot images/server_amd_ocp.image.json --query "check hpm fpga rails"
```
