# Building & Flashing TesseraOS for Raspberry Pi (Pi 4 & Pi 5)

This guide walks through verifying, building, packaging, and flashing a **TesseraOS** image onto a **Raspberry Pi 4 (`BCM2711`)** or **Raspberry Pi 5 (`BCM2712 + RP1`)** microSD card or NVMe drive.

---

## 1. Prerequisites

- **Python 3.9+** (`python3 --version`) — zero third-party pip packages required.
- **Clang** with freestanding AArch64 target support (included in Apple Xcode Command Line Tools on macOS, or `clang` on Linux):
  ```bash
  clang --target=aarch64-none-elf -ffreestanding -c -x c /dev/null -o /tmp/test_a64.o && rm /tmp/test_a64.o
  ```

---

## 2. Clone & Run Sanity Verification

```bash
git clone https://github.com/kvkdileep/tessera.git
cd tessera

# Run all compiler, driver, OS Agent, and Raspberry Pi packaging checks
python3 -m unittest discover -s tests -v
```

You can also simulate either Raspberry Pi target locally in the Virtual HAL harness before packaging:
```bash
python3 tessera_cli.py sim images/rpi5_os.image.json
python3 tessera_cli.py sim images/rpi4_os.image.json
```

---

## 3. Build the Flashable Raspberry Pi Image

### Option A: Raspberry Pi 5 (`BCM2712 + RP1`, includes PCIe & M.2 NVMe)
```bash
python3 tessera_cli.py flash-rpi images/rpi5_os.image.json --out build/rpi5
```

### Option B: Raspberry Pi 4 (`BCM2711`)
```bash
python3 tessera_cli.py flash-rpi images/rpi4_os.image.json --out build/rpi4
```

### What `flash-rpi` Produces
Inside `build/rpi5/` (or `build/rpi4/`), you will find:
- `tessera-rpi5.img` — **4.00 MB** (`4,194,304 bytes`) MBR + FAT16 bootable raw disk image containing:
  - `CONFIG.TXT` (`arm_64bit=1`, `enable_uart=1`, `kernel=kern2712.img` / `kernel8.img`)
  - `CMDLINE.TXT` (`console=serial0,115200 tessera.profile=laptop tessera.agent=search_terminal`)
  - `KERN2712.IMG` / `KERNEL8.IMG` — Freestanding AArch64 ELF objects compiled with `clang --target=aarch64-none-elf -ffreestanding -Os` for `core_scheduler`, `os_agent`, and all board drivers (`uart_16550`, `timer_clint`, `gpio_pinmux`, `spi_flash`, `i2c_sensor_bus`, `sdhci_emmc`, `rpi_mailbox`, `watchdog_wdt`, `nic_virtio_eth`, `power_pmu`, `fb_text_console`, plus `pcie_ecam` and `nvme_blk` on Pi 5).
  - `TESSERA.CAP` — JSON capability & TCB audit manifest.
  - `README.TXT` — Boot partition summary.
- `tessera-rpi5.img.xz` — LZMA-compressed image (`~2.7 KB`) ready for **Raspberry Pi Imager**.

---

## 4. Size Comparison vs. Official Raspberry Pi OS (64-bit)

`flash-rpi` prints a live size comparison in its JSON report:

| Image | Compressed (`.img.xz`) | Uncompressed (`.img`) | Kernel + Driver Payload |
| :--- | :--- | :--- | :--- |
| **Tessera RPi 4** (`tessera-rpi4`) | `2,640 bytes` (`0.0025 MB`) | `4.00 MB` | `10.46 KB` (13 AArch64 objects) |
| **Tessera RPi 5** (`tessera-rpi5`) | `2,736 bytes` (`0.0026 MB`) | `4.00 MB` | `12.03 KB` (15 AArch64 objects) |
| **Official Raspberry Pi OS Lite** | ~`536 MB` | ~`2,976 MB` | — |
| **Official Raspberry Pi OS Desktop** | ~`1,138 MB` | ~`5,500 MB` | — |

---

## 5. Flash to microSD / USB / NVMe

### Using Raspberry Pi Imager (GUI — macOS / Windows / Linux)
1. Open **Raspberry Pi Imager**.
2. Click **Choose OS → Use custom** and select `build/rpi5/tessera-rpi5.img.xz` (or `.img`).
3. Choose your microSD card / NVMe drive and click **Write**.

### Using `dd` on macOS
```bash
# 1. Identify your SD card device (e.g., /dev/disk4 — NEVER pick your system disk!)
diskutil list

# 2. Unmount the target disk
diskutil unmountDisk /dev/diskN

# 3. Flash raw image using /dev/rdiskN for fast raw writes
sudo dd if=build/rpi5/tessera-rpi5.img of=/dev/rdiskN bs=1m status=progress

# 4. Eject safely
diskutil eject /dev/diskN
```

### Using `dd` on Linux
```bash
lsblk
sudo dd if=build/rpi5/tessera-rpi5.img of=/dev/sdX bs=1M status=progress conv=fsync
```

---

## 6. Real-Hardware Boot Notes
- **Raspberry Pi 4 firmware blobs**: For Pi 4 physical silicon startup, mount the `TESSERA` FAT16 partition after flashing and copy `start4.elf`, `fixup4.dat`, and `bcm2711-rpi-4-b.dtb` from the official `raspberrypi/firmware` `boot/` directory.
- **Raspberry Pi 5**: Uses onboard boot EEPROM + `kern2712.img` + `bcm2712-rpi-5-b.dtb`.
- **Flat-linked silicon ELF/binary note**: On hosts with only Apple `clang` (without `ld.lld` / `llvm-objcopy`), `KERN2712.IMG` / `KERNEL8.IMG` packages the compiled freestanding AArch64 ELF `.o` bundle; attach an AArch64 linker script + `llvm-objcopy -O binary` when producing a bare-metal reset-vector image for direct hardware execution.

---

## 7. Preview the OS Agent Search Terminal Locally
```bash
python3 tessera_cli.py boot images/rpi5_os.image.json
```
Once booted, type natural-language tasks at `[ Search / Ask Tessera Agent > ] ` (e.g., `list all drivers and irq allocations`, `check system health`, `inspect nvme storage`).
