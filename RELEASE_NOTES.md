# Tessera Release Notes

Complete changelog of every commit and push on `main` (`https://github.com/kvkdileep/tessera.git`).

---

## Push & Sync Summary (`main` vs. `origin/main`)

| Release | Commit | Date | Status | Highlights |
| :--- | :--- | :--- | :--- | :--- |
| **v1.1.0** | *(HEAD)* | 2026-12-10 | Committed locally (pending push) | Agent Manager (`tess agent`), signed agent catalog (`pkg/agents_repo.json`), token mint/revoke, `/v1/agents/connect` & `/v1/agents/installed` |
| **v1.0.0** | `d58e6f3` | 2026-12-10 | Committed locally (pending push) | A/B OTA RootFS distro packager & iterative 5-gate Linux-distro readiness loop (`100%`) |
| **v0.9.5** | `18652f7` | 2026-12-10 | Committed locally (pending push) | Signed package manager (`pkg/repo.json`, dependency solver, atomic rollbacks) |
| **v0.9.0** | `986a521` | 2026-12-10 | Committed locally (pending push) | POSIX/Linux ABI syscall compatibility (`compat/linux_abi.tes`) & coreutils (`userland/`) |
| **v0.8.0** | `cadd94b` | 2026-12-10 | Committed locally (pending push) | Capability-scoped init supervisor (`init/`) & 5 core services (`services/`) |
| **v0.7.0** | `fe45a8b` | 2026-12-10 | Committed locally (pending push) | Default `full` capability packs across all 10 targets, `<300ms` fast CAS/parallel builds, universal `.img`/SBOM packager, `build-all` & `doctor` |
| **v0.6.0** | `d7dc4ef` | 2026-12-10 | Committed locally (pending push) | Server OCP OS for Intel/AMD x86_64 & ARM: MCTP/PLDM/SPDM/Redfish, eSPI/I3C/LTPI/CXL/RAS, 4 OCP sub-agents |
| **v0.5.0** | `a0948d3` | 2026-12-10 | Committed locally (pending push) | Linux-scale `MAINTAINERS` router, CAS incremental cache (`16.6x`), SMP/Slab/VFS, driver scaffolder, `scale-bench` |
| **v0.4.0** | `bdbab92` | 2026-12-10 | Committed locally (pending push) | Trap vectors, MMU/PMP/IPC, zero-alloc net stack, QEMU runner, SMT `@prove` |
| **v0.3.0** | `a30d471` | 2026-12-10 | Pushed to `origin/main` | Typed/linear/`@pre` checker, bare-metal boot stubs, MCP server, `tess evolve` |
| **v0.2.3** | `ab9d73c` | 2026-12-10 | Pushed to `origin/main` | TesseraKit build timing, size analytics, static analysis report, suggestions |
| **v0.2.2** | `26613c0` | 2026-12-10 | Pushed to `origin/main` | `README_RASPBERRY_PI.md` build & flashing guide |
| **v0.2.1** | `de19d88` | 2026-12-10 | Pushed to `origin/main` | Raspberry Pi 4/5 targets, SDHCI/Mailbox drivers, flashable `.img` packager |
| **v0.2.0** | `5ba4e53` | 2026-12-10 | Pushed to `origin/main` | Multi-form-factor driver matrix, `server` profile, OS Agent Search Terminal + A2A |
| **v0.1.0** | `a6248b5` | 2026-12-10 | Pushed to `origin/main` | Initial language verifier, TesseraKit, multi-profile kernel, agent telemetry |

*(Note: This release-notes commit itself is also local until pushed with `git push origin main`.)*

---

## v1.1.0 — Agent Manager & Secure OS API Plugin Bus
- Added [pkg/agents_repo.json](pkg/agents_repo.json) and [tesserakit/agent_mgr.py](tesserakit/agent_mgr.py) (`tessera_cli.py agent search|list|install|remove|rollback`): signed agent/plugin installation, dependency resolution, `approved_caps` least-privilege gating, automatic `TokenAuthority` token minting, and instant token/peer revocation on remove or rollback.
- Extended [os_agent/server.py](os_agent/server.py) with `POST /v1/agents/connect` and `GET /v1/agents/installed`, plus `unrevoke_peer` in [os_agent/auth.py](os_agent/auth.py).
- Integrated default OS agent provisioning into [tesserakit/distro.py](tesserakit/distro.py) (`DEFAULT_DISTRO_AGENTS`) and added [docs/AGENT_MANAGER.md](docs/AGENT_MANAGER.md).

---

## v1.0.0 — A/B OTA RootFS & Linux-Distribution Readiness Loop (`d58e6f3`)
- Added [tesserakit/distro.py](tesserakit/distro.py) (`tessera_cli.py distro-build`) assembling full kernel + drivers + init services + signed package DB + A/B OTA slots (`ota_slots.json`, `ota_switch_and_verify`).
- Added [tesserakit/distro_loop.py](tesserakit/distro_loop.py) (`tessera_cli.py distro-loop`) iteratively verifying all 5 distribution readiness pillars (`kernel_and_drivers`, `init_services`, `posix_userland`, `signed_pkg_mgr`, `ota_ab_rootfs`) to `100.0%`.
- Added [docs/DISTRO_ARCHITECTURE.md](docs/DISTRO_ARCHITECTURE.md), updated [MAINTAINERS.json](MAINTAINERS.json) and [.github/workflows/tessera-ci.yml](.github/workflows/tessera-ci.yml).

---

## v0.9.5 — Signed Package Manager & Atomic Rollbacks (`18652f7`)
- Added [pkg/repo.json](pkg/repo.json) and [tesserakit/pkg_mgr.py](tesserakit/pkg_mgr.py) (`tessera_cli.py pkg`) with HMAC/SHA-256 verification, dependency solving, capability escalation audit, and NixOS-style atomic generation rollbacks.

---

## v0.9.0 — POSIX/Linux ABI & Coreutils Userland (`986a521`)
- Added [compat/linux_abi.tes](compat/linux_abi.tes) and [arch/common/posix_bridge.c](arch/common/posix_bridge.c) translating POSIX syscalls (`read`, `write`, `getpid`, `socket`) onto Tessera capabilities.
- Added [userland/coreutils.py](userland/coreutils.py) (`uname`, `whoami`, `ls`, `cat`, `df`, `ps`, `dmesg`, `ip`, `service`) inside [os_agent/runtime.py](os_agent/runtime.py).

---

## v0.8.0 — Init Service Supervisor (`cadd94b`)
- Added [init/manager.py](init/manager.py) and `services/*.service.json` (`vfs-mount`, `net-a2a`, `ocp-telemetry`, `os-agent-shell`, `evolve-watchdog`) with topological boot ordering, crash recovery restarts, and capability enforcement.

---

## v0.7.0 — Full-Blown Capabilities Across Every Build (`fe45a8b`)
- **Full-Capability Pack Resolver (`tesserakit/cap_pack.py`):** Defaults all images (`capability_pack: "full"`) to auto-wire the complete kernel (`core_scheduler`, `os_agent`, `mmu_pmp`, `ipc_ring`, `percpu_smp`, `slab_region`, `vfs_cap`), zero-alloc net (`pkt_pool`, `mini_http`), OCP (`mctp`, `pldm`, `spdm`, `redfish_bridge`), and all board-supported peripheral drivers. Tightened `firmware_bare` (`128/48 KB`) and `iot_rtos` (`160/48 KB`) budgets cleanly.
- **Fast `<300ms` Build Pipeline (`tesserakit/builder.py`):** Enabled parallel `ThreadPoolExecutor` `clang` compilation + CAS caching in `tessera_cli.py build`.
- **Unified Full-Stack Runtime & Universal Packager (`arch/common/tessera_runtime.c`, `tesserakit/packager.py`):** Wired `mmu_pmp`, `percpu_smp`, `slab_region`, `vfs_cap`, `pkt_pool`, `mctp`, and `spdm` into `tessera_kernel_main()`, added universal `.img`/`.img.xz` + `sbom.json` + `TESSERA.CAP` packaging (`build --package`), and added `tessera_cli.py doctor`.
- **Fleet Orchestrator (`tesserakit/fleet.py`):** Added `tessera_cli.py build-all [--package]` building all 10 targets (`bare`, `rtos`, `mobile`, `laptop`, `server`, `rpi4`, `rpi5`, `server_intel_ocp`, `server_amd_ocp`, `server_arm_ocp`) with `build/fleet_report.json`.

---

## v0.6.0 — Server-Grade OCP OS (Intel Xeon, AMD EPYC & ARM Neoverse) (`d7dc4ef`)
- **Server Arch, Boards & Images (`arch/x86_64/`, `boards/`, `images/`):** Added [arch/x86_64/boot.S](arch/x86_64/boot.S), `trap.S`, `server.ld`; OCP server boards [boards/x86_64_intel_ocp.board.json](boards/x86_64_intel_ocp.board.json), [boards/x86_64_amd_ocp.board.json](boards/x86_64_amd_ocp.board.json), [boards/aarch64_neoverse_ocp.board.json](boards/aarch64_neoverse_ocp.board.json); and image manifests `server_intel_ocp`, `server_amd_ocp`, `server_arm_ocp`.
- **OCP Sideband & Hardware Drivers (`drivers/`):** Added [drivers/espi_kcs_bmc.tes](drivers/espi_kcs_bmc.tes), [drivers/i3c_sideband.tes](drivers/i3c_sideband.tes), [drivers/hpm_fpga_ltpi.tes](drivers/hpm_fpga_ltpi.tes), [drivers/pcie_vdm_cxl.tes](drivers/pcie_vdm_cxl.tes), and [drivers/ras_telemetry.tes](drivers/ras_telemetry.tes).
- **OCP Protocols (`ocp/` & `arch/common/`):** Added [ocp/mctp.tes](ocp/mctp.tes), [ocp/pldm.tes](ocp/pldm.tes), [ocp/spdm.tes](ocp/spdm.tes), [ocp/redfish_bridge.tes](ocp/redfish_bridge.tes), and [arch/common/ocp_transport_bridge.c](arch/common/ocp_transport_bridge.c) enforcing strict SPDM attestation before peripheral binding.
- **OCP Sub-Agents (`os_agent/`):** Added [os_agent/ocp_subagents.py](os_agent/ocp_subagents.py) (`bbmc-agent`, `hpm-fpga-agent`, `attestation-agent`, `ras-telemetry-agent`), new `ocp.*` capabilities in [os_agent/auth.py](os_agent/auth.py), and search-terminal intent routing in [os_agent/runtime.py](os_agent/runtime.py).
- **Docs & Governance:** Added [docs/OCP_SERVER_ARCHITECTURE.md](docs/OCP_SERVER_ARCHITECTURE.md) and `ocp/` routing in [MAINTAINERS.json](MAINTAINERS.json).
- **Verification:** `30 / 30` tests passing; `server-intel-ocp` builds cleanly in `382.35 ms` (`19,016 B` compiled `.o`, `A+ 100/100`).

---

## v0.5.0 — Linux-Scale Federation, Incremental CAS Builds & SMP/Slab/VFS Core (`a0948d3`)
- **Roadmap & Governance:** Added [docs/LINUX_SCALE_ROADMAP.md](docs/LINUX_SCALE_ROADMAP.md) (`v0.5` → `v0.8`), [MAINTAINERS.json](MAINTAINERS.json), and [tesserakit/maintainers.py](tesserakit/maintainers.py) (`tessera_cli.py maintainers`) routing changed files to subsystem owners and TCB gates.
- **Incremental CAS Build Cache:** Added [tesserakit/cache.py](tesserakit/cache.py) integrated into [tesserakit/builder.py](tesserakit/builder.py) and [tesserakit/reporter.py](tesserakit/reporter.py), skipping unchanged `clang` compilations (`50`-driver benchmark: `915.52 ms` cold → `55.07 ms` incremental, **`16.62x` speedup**, `98.0%` hit rate).
- **Scalable Kernel Primitives (`kernel/`):** Added [kernel/percpu_smp.tes](kernel/percpu_smp.tes) (`percpu_slot_index`, `smp_send_ipi_resched`), [kernel/slab_region.tes](kernel/slab_region.tes) (`linear struct SlabObject`, `pool<SlabObject, 64>`), and [kernel/vfs_cap.tes](kernel/vfs_cap.tes) (`linear struct FileHandle`, capability-checked VFS reads/closes).
- **Driver SDK & Scale Benchmark:** Added [tesserakit/scale_bench.py](tesserakit/scale_bench.py) (`tessera_cli.py new-driver`, `tessera_cli.py scale-bench`).
- **Verification:** `26 / 26` tests passing; `7 / 7` workspace image manifests verified.

---

## v0.4.0 — Trap Vectors, Memory Isolation, Zero-Alloc Net Stack, QEMU Runner & SMT (`bdbab92`)
**Changes (`21 files changed, +871 / -23`):**
- **Interrupt & Exception Vectors (`arch/`):** Added AArch64 `VBAR_EL1` vector table ([arch/aarch64/vectors.S](arch/aarch64/vectors.S)), RISC-V trap stubs ([arch/riscv64/trap.S](arch/riscv64/trap.S), [arch/riscv32/trap.S](arch/riscv32/trap.S)), vector initialization in [arch/aarch64/boot.S](arch/aarch64/boot.S), and `tessera_irq_dispatch` in [arch/common/tessera_runtime.c](arch/common/tessera_runtime.c).
- **Kernel Isolation & Linear IPC (`kernel/`):** Added [kernel/mmu_pmp.tes](kernel/mmu_pmp.tes) (`pmp_configure_region`, `mmu_map_driver_page`) and [kernel/ipc_ring.tes](kernel/ipc_ring.tes) (`linear struct IpcSlot` consumed cleanly via `consume(slot)`).
- **Zero-Alloc Networking (`net/` & `arch/common/`):** Added [net/pkt_pool.tes](net/pkt_pool.tes) (`linear struct NetBuf`, `pool<NetBuf, 32>`), [net/mini_http.tes](net/mini_http.tes) (ARP/IPv4/HTTP auth), and [arch/common/net_agent_bridge.c](arch/common/net_agent_bridge.c) bridging Ethernet frames to `os_agent.tes`. Added pool field typing in [tessera/static_types.py](tessera/static_types.py).
- **Live QEMU Runner & CI (`tesserakit/`):** Added [tesserakit/qemu_runner.py](tesserakit/qemu_runner.py) with serial expect checking (`virtual-hal-fallback` when QEMU is absent) and updated [.github/workflows/tessera-ci.yml](.github/workflows/tessera-ci.yml) with `qemu-system-arm` and `qemu-system-misc`.
- **SMT `@prove(...)` & `evolve --branch`:** Added [tessera/smt_check.py](tessera/smt_check.py) (built-in bitmask verifier + `QF_BV` SMT-LIBv2 / optional `z3`), wired into [tessera/checker.py](tessera/checker.py), and added `evolve --branch` PR-envelope synthesis in [telemetry/evolver.py](telemetry/evolver.py) and [tessera_cli.py](tessera_cli.py).
- **Verification:** `22 / 22` tests passing (`tests/test_tessera.py`).

---

## v0.3.0 — Typed/Linear/`@pre` Compiler, Bare-Metal Boot Stubs, MCP Server & `tess evolve` (`a30d471`)
**Changes (`27 files changed, +1925 / -19`, pushed to `origin/main`):**
- **Compiler Core (`tessera/`):** Added typed expression AST ([tessera/expr.py](tessera/expr.py)), static type/linear/interval checker ([tessera/static_types.py](tessera/static_types.py)), `linear struct` & `pool<T, N>` parsing/formatting/C99 lowering (`E1010`–`E1012`, `E5001`–`E5003`, `E6001`), and `#ifdef TESSERA_REAL_MMIO` volatile register barriers in [tessera/codegen_c.py](tessera/codegen_c.py).
- **Bare-Metal Startup & Linkers (`arch/`):** Added startup assembly and linker scripts for AArch64 RPi 4/5 ([arch/aarch64/boot.S](arch/aarch64/boot.S), `rpi4.ld`, `rpi5.ld`), RISC-V 64 (`boot.S`, `virt.ld`), and RISC-V 32 (`boot.S`, `virt.ld`), plus freestanding UART Search Shell entry [arch/common/tessera_runtime.c](arch/common/tessera_runtime.c) and `ld.lld` auto-linking in [tesserakit/rpi_flash.py](tesserakit/rpi_flash.py).
- **Agent Protocol & MCP (`os_agent/`):** Added sub-token capability `attenuate`, `revoke_token`/`revoke_peer` in [os_agent/auth.py](os_agent/auth.py) and [os_agent/server.py](os_agent/server.py), durable JSONL job auditing in [os_agent/runtime.py](os_agent/runtime.py), and stdio JSON-RPC MCP server [os_agent/mcp.py](os_agent/mcp.py) (`tessera_cli.py mcp-serve`).
- **Self-Improvement (`telemetry/`):** Added [telemetry/evolver.py](telemetry/evolver.py) (`tessera_cli.py evolve`) and automatic `check` friction logging with strict TCB auto-edit protection.
- **Verification:** `18 / 18` tests passing.

---

## v0.2.3 — TesseraKit Build Timing, Size Analytics, Static Analysis & Suggestions (`ab9d73c`)
**Changes (`7 files changed, +515 / -10`, pushed to `origin/main`):**
- Added [tesserakit/analyzer.py](tesserakit/analyzer.py) (`SA001`–`SA005` findings, quality score/grade, TCB/IRQ/MMIO audits, synthesized improvements) and [tesserakit/reporter.py](tesserakit/reporter.py) (`format_build_report`).
- Instrumented [tesserakit/builder.py](tesserakit/builder.py) for per-stage timings (`graph`, `verify`, `codegen`, `clang`, `analysis`), actual generated C99 and compiled `.o` byte sizes, and persistent `<out>/build_report.json`.
- Updated `tessera_cli.py build` (`--format summary|json|both`) and embedded analytics in `RpiPackageReport`.
- **Verification:** `14 / 14` tests passing.

---

## v0.2.2 — Raspberry Pi Build & Flashing Documentation (`26613c0`)
**Changes (`2 files changed, +118 / -0`, pushed to `origin/main`):**
- Added [README_RASPBERRY_PI.md](README_RASPBERRY_PI.md) with prerequisites, `flash-rpi` commands, Official Raspberry Pi OS size comparisons, `dd` / Raspberry Pi Imager flashing instructions, silicon firmware notes, and local OS Agent boot preview.
- Linked from [README.md](README.md).

---

## v0.2.1 — Raspberry Pi 4/5 Targets, SDHCI/Mailbox Drivers & Flashable `.img` Packager (`de19d88`)
**Changes (`14 files changed, +684 / -2`, pushed to `origin/main`):**
- Added [drivers/sdhci_emmc.tes](drivers/sdhci_emmc.tes) and [drivers/rpi_mailbox.tes](drivers/rpi_mailbox.tes); expanded `spi_flash.tes` & `i2c_sensor_bus.tes` to `laptop`/`server` profiles.
- Added [boards/rpi4_bcm2711.board.json](boards/rpi4_bcm2711.board.json), [boards/rpi5_bcm2712.board.json](boards/rpi5_bcm2712.board.json), [images/rpi4_os.image.json](images/rpi4_os.image.json), and [images/rpi5_os.image.json](images/rpi5_os.image.json).
- Added [tesserakit/rpi_flash.py](tesserakit/rpi_flash.py) (`tessera_cli.py flash-rpi`) building 4.00 MB MBR+FAT16 `.img` + ~2.7 KB `.img.xz` packages with AArch64 freestanding `.o` objects and size comparisons vs. Official Raspberry Pi OS Lite & Desktop.
- **Verification:** `13 / 13` tests passing.

---

## v0.2.0 — Multi-Form-Factor Drivers, `server` Profile & OS Agent Search Terminal (`5ba4e53`)
**Changes (`36 files changed, +1503 / -57`, pushed to `origin/main`):**
- Added `server` profile in [tessera/checker.py](tessera/checker.py) and bitwise operators (`<<`, `>>`, `|`, `^`, `~`, `%`) in [tessera/lexer.py](tessera/lexer.py).
- Added 9 new drivers (`gpio_pinmux`, `spi_flash`, `i2c_sensor_bus`, `watchdog_wdt`, `nvme_blk`, `nic_virtio_eth`, `pcie_ecam`, `power_pmu`, `fb_text_console`), [kernel/os_agent.tes](kernel/os_agent.tes), and 5 form-factor boards/images (`bare`, `rtos`, `mobile`, `laptop`, `server`).
- Built `os_agent/` (`auth.py`, `runtime.py`, `terminal.py`, `server.py`) providing the Google-search-style boot prompt (`tessera_cli.py boot`) and HMAC capability-scoped A2A HTTP/JSON gateway (`agent-serve`, `agent-token`).
- **Verification:** `12 / 12` tests passing.

---

## v0.1.0 — Initial Foundation (`a6248b5`)
**Changes (`32 files changed, +2820 / -0`, pushed to `origin/main`):**
- Created `tessera/` compiler frontend (`lexer`, `parser`, `ast_nodes`, `checker` with `effect`/`cap`/`wcet`/`trusted_hw` rules and JSON `fixit`s, canonical `formatter`, C99 `codegen_c`).
- Created `tesserakit/` declarative builder (`manifest`, `graph` conflict detector + `diff-caps`, `builder` with `clang` C99 compilation & Virtual HAL `sim`).
- Created `telemetry/` friction collector & TCB-guarded analyzer, `AGENTS.md`, `CONTRIBUTING.md`, `docs/`, starter drivers/kernel, CI workflow, and initial `unittest` suite (`10 / 10` passing).
