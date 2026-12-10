# TesseraCore Kernel & Multi-Profile Architecture

TesseraCore shares one language, capability substrate, and driver model across five compile-time profiles:

| Profile | Target | Memory Model | Scheduler | Driver Isolation |
| :--- | :--- | :--- | :--- | :--- |
| `bare` | BootROM, TEE, MCU Firmware | Physical / PMP / TrustZone (`no_alloc`) | Single-thread / state machine | Statically linked, cap-scoped |
| `rtos` | IoT MCUs, Hard Real-Time | Static MPU/PMP + pools (`no_alloc`) | Tickless priority-ceiling | MPU-partitioned static tasks |
| `mobile` | Phones, Edge AI | Full MMU + PAC/MTE/ASLR | Energy-aware EAS | User-space capability processes |
| `laptop` | Workstations | Full MMU + IOMMU + NUMA | Multi-core SMP + RT class | Restartable driver domains + Search Terminal |
| `server` | Cloud / Bare-Metal Servers | Full MMU + IOMMU + NUMA | Throughput + RT class | Restartable driver domains + A2A Gateway |

## Driver Matrix (`drivers/*.tes`)
- **Core / Bus**: `uart_16550.tes`, `timer_clint.tes`, `gpio_pinmux.tes`, `spi_flash.tes`, `i2c_sensor_bus.tes`, `pcie_ecam.tes`
- **Storage / Net / Power / Reliability**: `nvme_blk.tes`, `nic_virtio_eth.tes`, `power_pmu.tes`, `watchdog_wdt.tes`
- **Agent Terminal Surface**: `fb_text_console.tes` + `kernel/os_agent.tes`

Drivers are written once against capability-scoped MMIO/IRQ handles (`cap<MMIO(...)>`). `TesseraKit` compiles the exact same driver into a zero-alloc static module under `bare`/`rtos`, or an isolated service under `mobile`/`laptop`/`server`.
