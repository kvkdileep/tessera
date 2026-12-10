# TesseraCore Kernel & Multi-Profile Architecture

TesseraCore shares one language, capability substrate, and driver model across four compile-time profiles:

| Profile | Target | Memory Model | Scheduler | Driver Isolation |
| :--- | :--- | :--- | :--- | :--- |
| `bare` | BootROM, TEE, Firmware | Physical / PMP / TrustZone (`no_alloc`) | Single-thread / state machine | Statically linked, cap-scoped |
| `rtos` | IoT MCUs, Hard Real-Time | Static MPU/PMP + pools (`no_alloc`) | Tickless priority-ceiling | MPU-partitioned static tasks |
| `mobile` | Phones, Edge AI | Full MMU + PAC/MTE/ASLR | Energy-aware EAS | User-space capability processes |
| `laptop` | Workstations, Servers | Full MMU + IOMMU + NUMA | Multi-core SMP + RT class | Restartable driver domains |

## Why One Substrate Works
Drivers in `drivers/*.tes` are written once against capability-scoped MMIO/IRQ handles (`cap<MMIO(...)>`). `TesseraKit` compiles the exact same driver into a zero-alloc static module under `rtos`/`bare`, or an MMU-isolated service under `mobile`/`laptop`.
