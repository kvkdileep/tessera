# Why Tessera Exists: Vision & Intent

**Tessera** was created to answer a simple question:

> *What would an operating system, systems programming language, and build ecosystem look like if we designed them from scratch for **ultra-lightweight capability security**, **every hardware form factor from 64 KB MCUs to OCP cloud servers**, and **first-class collaboration between humans and AI agents**?*

---

## 1. The Problems Tessera Was Created to Solve

1. **Fragmented OS & Firmware Stacks**
   Teams today maintain separate languages, drivers, and build pipelines for firmware, RTOS nodes, edge devices, laptops, and servers. **Tessera** unifies them on one capability-scoped substrate (`bare`, `rtos`, `mobile`, `laptop`, `server`), compiling the exact same `.tes` driver logic down to tiny zero-alloc embedded targets or full multi-core server builds.
2. **Ambient Authority & Unverified Drivers**
   In traditional C kernels, any buggy or compromised driver can scribble anywhere in memory or touch arbitrary MMIO/IRQs. In **Tessera**, hardware access is impossible without an unforgeable `cap<...>` parameter, `effect(irq_safe, no_alloc, no_panic, wcet <= N)` contracts, `linear struct` resource tracking, and explicit `trusted_hw @invariant(...)` TCB boundaries.
3. **Hostile Developer & Agent Tooling (Yocto / Macro C)**
   Textual C macros, multi-hour opaque Yocto/BitBake layers, and multi-page compiler errors slow down both humans and AI agents. **Tessera** replaces them with canonical macro-free syntax (`tess fmt`), machine-applicable JSON `fixit`s (`tess check --diag=json`), declarative board/image graphs (`TesseraKit`), `16.6x` CAS incremental rebuilds, and instant end-of-build timing/size/static-analysis reports.
4. **Bloated GUIs Where Intelligence Belongs**
   Modern servers and laptops don't need gigabytes of desktop clutter to manage hardware. **TesseraOS** boots straight into a **Google-search-style OS Agent Terminal** (`[ Search / Ask Tessera Agent > ]`) backed by authenticated capability tokens (`os_agent/`), **MCP** (`mcp-serve`), and specialized **OCP hardware sub-agents** (`bbmc-agent`, `hpm-fpga-agent`, `attestation-agent`, `ras-telemetry-agent`).
5. **A Self-Improving Open-Source Loop**
   Instead of letting contributor friction go unnoticed, **Tessera** captures build/diagnostic friction and synthesizes guarded improvement proposals (`tess evolve --branch`), while enforcing an **Immutable Security Constitution** that blocks any automated weakening of the Trusted Computing Base (`tessera/`, `kernel/`, `arch/`).

---

## 2. How Humans & AI Agents Can Contribute Today

| Contributor Focus | Where to Start | Commands |
| :--- | :--- | :--- |
| **Add a Hardware Driver** | Scaffold & verify a `cap<MMIO(...)>` driver | `python3 tessera_cli.py new-driver can_bus --mmio can0` |
| **Support a New Board / SoC** | Add `boards/<board>.board.json` + `images/*.image.json` | `python3 tessera_cli.py build images/<target>.image.json` |
| **Expand OCP Server Protocols** | Contribute to `ocp/` (`mctp`, `pldm`, `spdm`, `redfish`) & `os_agent/` | `python3 tessera_cli.py boot images/server_amd_ocp.image.json` |
| **Connect External AI Agents** | Plug in via stdio MCP or authenticated A2A HTTP/JSON | `python3 tessera_cli.py mcp-serve` |
| **Check PR Routing & Sanity** | Follow [AGENTS.md](AGENTS.md) & [MAINTAINERS.json](MAINTAINERS.json) | `python3 tessera_cli.py maintainers <changed_files>` |

Run the full verification suite before any PR:
```bash
python3 -m unittest discover -s tests -v
```
