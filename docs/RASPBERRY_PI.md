# Flashing TesseraOS on Raspberry Pi (Pi 4 & Pi 5)

Tessera targets both **Raspberry Pi 4 (BCM2711)** (`images/rpi4_os.image.json`) and **Raspberry Pi 5 (BCM2712 + RP1)** (`images/rpi5_os.image.json`) with full capability-scoped drivers (`uart`, `timer`, `gpio`, `spi`, `i2c`, `sdhci/emmc`, `mailbox`, `watchdog`, `ethernet`, `pmu`, `fb_text_console`, and `pcie` + `nvme` on Pi 5).

## Build a Flashable `.img` / `.img.xz`
```bash
python3 tessera_cli.py flash-rpi images/rpi5_os.image.json --out build/rpi5
```

This generates:
- `build/rpi5/tessera-rpi5.img` — 4 MiB MBR + FAT16 bootable raw image containing `CONFIG.TXT`, `CMDLINE.TXT`, `KERN2712.IMG` (AArch64 ELF objects compiled with `clang --target=aarch64-none-elf -ffreestanding -Os`), `TESSERA.CAP`, and `README.TXT`.
- `build/rpi5/tessera-rpi5.img.xz` — LZMA-compressed image for Raspberry Pi Imager (*Use Custom*).

## Flashing Notes
- **Raspberry Pi 5**: Onboard boot EEPROM initializes DRAM/PCIe and loads `kern2712.img` + DTB directly from the FAT16 boot partition.
- **Raspberry Pi 4**: Add Raspberry Pi Foundation's proprietary GPU blobs (`start4.elf`, `fixup4.dat`, `bcm2711-rpi-4-b.dtb` from `raspberrypi/firmware`) to the FAT16 `TESSERA` boot partition for real-silicon VideoCore startup.
- **Size vs Official Raspberry Pi OS**: Because Tessera has no GNU/Debian desktop or systemd userland and boots straight into the capability-scoped OS Agent Search Terminal, the raw `.img` is **4.00 MB** (`< 0.15%` of Official Raspberry Pi OS Lite's ~2,976 MB raw footprint) and `< 0.05 MB` compressed `.img.xz` (vs ~536 MB for Official Lite `.img.xz` and ~1,138 MB for Official Desktop `.img.xz`).
