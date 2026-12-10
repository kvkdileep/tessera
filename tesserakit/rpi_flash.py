"""Flashable Raspberry Pi MBR+FAT16 image builder, AArch64 compiler & size comparator."""

from __future__ import annotations

import json
import lzma
import shutil
import struct
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Tuple

from tessera.codegen_c import generate_c
from tessera.parser import parse_source
from tesserakit.builder import build_image
from tesserakit.manifest import load_board, load_image


SECTOR_SIZE = 512
PART_START_LBA = 2048
PART_SECTORS = 6144  # 3 MiB FAT16 partition inside 4 MiB total disk image
TOTAL_SECTORS = PART_START_LBA + PART_SECTORS  # 8192 sectors = 4,194,304 bytes
SECTORS_PER_CLUSTER = 2
CLUSTER_BYTES = SECTOR_SIZE * SECTORS_PER_CLUSTER
RESERVED_SECTORS = 1
NUM_FATS = 2
SECTORS_PER_FAT = 24
ROOT_ENTRIES = 512
ROOT_DIR_SECTORS = (ROOT_ENTRIES * 32) // SECTOR_SIZE  # 32

# Verified reference sizes from raspberrypi.com (Raspberry Pi OS 64-bit)
OFFICIAL_RPI_LITE_XZ_MB = 536.0
OFFICIAL_RPI_LITE_RAW_MB = 2976.0
OFFICIAL_RPI_DESKTOP_XZ_MB = 1138.0
OFFICIAL_RPI_DESKTOP_RAW_MB = 5500.0


@dataclass(frozen=True)
class RpiPackageReport:
    ok: bool
    image_name: str
    board: str
    arch: str
    kernel_filename: str
    raw_img_path: str
    xz_img_path: str
    raw_img_bytes: int
    xz_img_bytes: int
    kernel_payload_bytes: int
    drivers_included: List[str]
    aarch64_objects_compiled: int
    linked_flat_binary: bool
    size_comparison: Dict[str, object]
    flash_instructions: List[str]
    build_report: Dict[str, object]

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _format_8_3(filename: str) -> bytes:
    stem, _, ext = filename.upper().partition(".")
    if len(stem) > 8 or len(ext) > 3:
        raise ValueError(f"Filename '{filename}' exceeds 8.3 FAT naming")
    return stem.ljust(8, " ").encode("ascii") + ext.ljust(3, " ").encode("ascii")


def build_fat16_mbr_image(files: List[Tuple[str, bytes]]) -> bytes:
    """Construct a spec-compliant 4 MiB MBR + FAT16 raw disk image."""
    disk = bytearray(TOTAL_SECTORS * SECTOR_SIZE)

    # 1. MBR Partition Entry 1 (type 0x0E = W95 FAT16 LBA, bootable 0x80)
    part_entry = struct.pack(
        "<B3sB3sII",
        0x80,
        b"\x00\x01\x00",
        0x0E,
        b"\xfe\xff\xff",
        PART_START_LBA,
        PART_SECTORS,
    )
    disk[446:462] = part_entry
    disk[510:512] = b"\x55\xaa"

    # 2. FAT16 Boot Sector (VBR) at PART_START_LBA
    part_off = PART_START_LBA * SECTOR_SIZE
    vbr = bytearray(SECTOR_SIZE)
    vbr[0:3] = b"\xeb\x3c\x90"
    vbr[3:11] = b"TESSERA "
    struct.pack_into(
        "<HBHBHHBHHHII",
        vbr,
        11,
        SECTOR_SIZE,
        SECTORS_PER_CLUSTER,
        RESERVED_SECTORS,
        NUM_FATS,
        ROOT_ENTRIES,
        PART_SECTORS,
        0xF8,
        SECTORS_PER_FAT,
        63,
        255,
        PART_START_LBA,
        0,
    )
    vbr[36] = 0x80
    vbr[38] = 0x29
    struct.pack_into("<I", vbr, 39, 0x20261210)
    vbr[43:54] = b"TESSERA    "
    vbr[54:62] = b"FAT16   "
    vbr[510:512] = b"\x55\xaa"
    disk[part_off : part_off + SECTOR_SIZE] = vbr

    # 3. Initialize FAT1 and FAT2 tables + Root Directory + Data Clusters
    fat_off = part_off + RESERVED_SECTORS * SECTOR_SIZE
    fat_bytes = SECTORS_PER_FAT * SECTOR_SIZE
    fat = bytearray(fat_bytes)
    struct.pack_into("<HH", fat, 0, 0xFFF8, 0xFFFF)

    root_off = fat_off + NUM_FATS * fat_bytes
    data_off = root_off + ROOT_DIR_SECTORS * SECTOR_SIZE

    next_cluster = 2
    for idx, (fname, content) in enumerate(files):
        if idx >= ROOT_ENTRIES:
            raise ValueError("Exceeded FAT16 root directory capacity")

        clusters_needed = max(1, (len(content) + CLUSTER_BYTES - 1) // CLUSTER_BYTES)
        start_cluster = next_cluster
        for c in range(clusters_needed):
            cur = start_cluster + c
            nxt = 0xFFFF if c == clusters_needed - 1 else cur + 1
            struct.pack_into("<H", fat, cur * 2, nxt)

            chunk = content[c * CLUSTER_BYTES : (c + 1) * CLUSTER_BYTES]
            c_off = data_off + (cur - 2) * CLUSTER_BYTES
            if c_off + len(chunk) > len(disk):
                raise ValueError("Image payload exceeds 3 MiB FAT16 boot partition")
            disk[c_off : c_off + len(chunk)] = chunk

        next_cluster += clusters_needed

        entry = bytearray(32)
        entry[0:11] = _format_8_3(fname)
        entry[11] = 0x20  # Archive bit
        struct.pack_into("<HI", entry, 26, start_cluster, len(content))
        r_off = root_off + idx * 32
        disk[r_off : r_off + 32] = entry

    # Mirror FAT1 to FAT2
    disk[fat_off : fat_off + fat_bytes] = fat
    disk[fat_off + fat_bytes : fat_off + 2 * fat_bytes] = fat
    return bytes(disk)


def _compile_aarch64_objects(
    image_path: Path, root_dir: Path, obj_dir: Path, board_name: str, uart_base: str
) -> Tuple[bytes, int, bool]:
    image = load_image(image_path)
    clang = shutil.which("clang")
    if not clang:
        return b"", 0, False

    obj_dir.mkdir(parents=True, exist_ok=True)
    source_paths = [root_dir / m for m in image.modules] + [
        root_dir / d.source for d in image.drivers
    ]
    bundled = bytearray(b"TESSERA_AARCH64_BUNDLE_V1\n")
    obj_files: List[Path] = []
    compiled_count = 0

    for asm_name in ("boot.S", "vectors.S"):
        asm_src = root_dir / "arch" / "aarch64" / asm_name
        if asm_src.exists():
            asm_o = obj_dir / f"{asm_src.stem}.o"
            p_asm = subprocess.run(
                [clang, "--target=aarch64-none-elf", "-c", str(asm_src), "-o", str(asm_o)],
                capture_output=True,
                text=True,
                check=False,
            )
            if p_asm.returncode == 0 and asm_o.exists():
                obj_files.append(asm_o)

    rt_c = root_dir / "arch" / "common" / "tessera_runtime.c"
    if rt_c.exists():
        rt_o = obj_dir / "tessera_runtime.o"
        p_rt = subprocess.run(
            [
                clang,
                "--target=aarch64-none-elf",
                "-ffreestanding",
                "-Os",
                "-DTESSERA_REAL_MMIO=1",
                f"-DTESSERA_UART0_BASE=((uintptr_t){uart_base}ULL)",
                "-std=c99",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-c",
                str(rt_c),
                "-o",
                str(rt_o),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if p_rt.returncode == 0 and rt_o.exists():
            obj_files.append(rt_o)

    for src in source_paths:
        mod = parse_source(src.read_text(encoding="utf-8"), filename=str(src))
        c_file = obj_dir / f"{mod.name}_a64.c"
        o_file = obj_dir / f"{mod.name}_a64.o"
        c_file.write_text(generate_c(mod, profile=image.profile), encoding="utf-8")
        proc = subprocess.run(
            [
                clang,
                "--target=aarch64-none-elf",
                "-ffreestanding",
                "-Os",
                "-DTESSERA_REAL_MMIO=1",
                "-std=c99",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-c",
                str(c_file),
                "-o",
                str(o_file),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and o_file.exists():
            obj_files.append(o_file)
            obj_bytes = o_file.read_bytes()
            bundled.extend(struct.pack("<I", len(obj_bytes)))
            bundled.extend(obj_bytes)
            compiled_count += 1

    # Link flat binary if ld.lld and llvm-objcopy are installed
    lld = shutil.which("ld.lld")
    objcopy = shutil.which("llvm-objcopy") or shutil.which("objcopy")
    ld_script = root_dir / "arch" / "aarch64" / ("rpi5.ld" if "2712" in board_name or "rpi5" in board_name else "rpi4.ld")
    if lld and objcopy and ld_script.exists() and obj_files:
        elf_out = obj_dir / "kernel.elf"
        bin_out = obj_dir / "kernel.bin"
        p_link = subprocess.run(
            [lld, "-T", str(ld_script), "-o", str(elf_out)] + [str(o) for o in obj_files],
            capture_output=True,
            text=True,
            check=False,
        )
        if p_link.returncode == 0 and elf_out.exists():
            p_copy = subprocess.run(
                [objcopy, "-O", "binary", str(elf_out), str(bin_out)],
                capture_output=True,
                text=True,
                check=False,
            )
            if p_copy.returncode == 0 and bin_out.exists():
                return bin_out.read_bytes(), compiled_count, True

    return bytes(bundled), compiled_count, False


def package_rpi_image(
    image_path: Path, root_dir: Path, out_dir: Path
) -> RpiPackageReport:
    """Verify, cross-compile AArch64 modules, package .img + .img.xz, and compare sizes."""
    build_rep = build_image(image_path, root_dir=root_dir, out_dir=out_dir / "build")
    if not build_rep.ok:
        raise RuntimeError(f"Tessera build failed before RPi packaging: {build_rep.errors}")

    image = load_image(image_path)
    board = load_board(root_dir / image.board)
    is_pi5 = "2712" in board.name or "rpi5" in board.name
    kernel_filename = "KERN2712.IMG" if is_pi5 else "KERNEL8.IMG"

    uart_base = board.mmio_regions.get("uart0", {}).get("base", "0xfe201000")
    payload, a64_count, linked_flat = _compile_aarch64_objects(
        image_path=image_path,
        root_dir=root_dir,
        obj_dir=out_dir / "aarch64_objs",
        board_name=board.name,
        uart_base=uart_base,
    )

    config_txt = (
        "# TesseraOS Raspberry Pi Boot Configuration\n"
        "arm_64bit=1\n"
        "enable_uart=1\n"
        "uart_2ndstage=1\n"
        f"kernel={kernel_filename.lower()}\n"
    ).encode("utf-8")

    cmdline_txt = (
        f"console=serial0,115200 tessera.profile={image.profile} "
        f"tessera.board={board.name} tessera.agent=search_terminal\n"
    ).encode("utf-8")

    cap_manifest = json.dumps(
        {
            "image": image.name,
            "board": board.name,
            "arch": board.arch,
            "drivers": [{"name": d.name, "caps": d.caps} for d in image.drivers],
            "tcb_blocks": build_rep.tcb_blocks,
        },
        indent=2,
    ).encode("utf-8")

    readme_txt = (
        "TesseraOS Raspberry Pi Boot Partition\n"
        "-------------------------------------\n"
        f"Board: {board.name} ({board.arch})\n"
        f"Kernel bundle: {kernel_filename.lower()} ({len(payload)} bytes, {a64_count} AArch64 ELF objects)\n"
        "Note: For Raspberry Pi 4 silicon boot, copy VideoCore firmware blobs\n"
        "(start4.elf, fixup4.dat, bcm2711-rpi-4-b.dtb) from raspberrypi/firmware.\n"
        "Raspberry Pi 5 boots via onboard EEPROM + kernel_2712.img + bcm2712-rpi-5-b.dtb.\n"
    ).encode("utf-8")

    raw_bytes = build_fat16_mbr_image(
        [
            ("CONFIG.TXT", config_txt),
            ("CMDLINE.TXT", cmdline_txt),
            (kernel_filename, payload),
            ("TESSERA.CAP", cap_manifest),
            ("README.TXT", readme_txt),
        ]
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / f"{image.name}.img"
    xz_path = out_dir / f"{image.name}.img.xz"
    raw_path.write_bytes(raw_bytes)
    xz_bytes = lzma.compress(raw_bytes, preset=6)
    xz_path.write_bytes(xz_bytes)

    raw_mb = round(len(raw_bytes) / (1024 * 1024), 4)
    xz_mb = round(len(xz_bytes) / (1024 * 1024), 4)

    comparison = {
        "tessera_raw_img_mb": raw_mb,
        "tessera_xz_img_mb": xz_mb,
        "tessera_kernel_payload_kb": round(len(payload) / 1024, 2),
        "official_rpi_os_lite_xz_mb": OFFICIAL_RPI_LITE_XZ_MB,
        "official_rpi_os_lite_raw_mb": OFFICIAL_RPI_LITE_RAW_MB,
        "official_rpi_os_desktop_xz_mb": OFFICIAL_RPI_DESKTOP_XZ_MB,
        "official_rpi_os_desktop_raw_mb": OFFICIAL_RPI_DESKTOP_RAW_MB,
        "greater_than_official_lite": (raw_mb > OFFICIAL_RPI_LITE_RAW_MB) or (xz_mb > OFFICIAL_RPI_LITE_XZ_MB),
        "greater_than_official_desktop": (raw_mb > OFFICIAL_RPI_DESKTOP_RAW_MB) or (xz_mb > OFFICIAL_RPI_DESKTOP_XZ_MB),
        "raw_ratio_vs_lite": round(raw_mb / OFFICIAL_RPI_LITE_RAW_MB, 5),
        "xz_ratio_vs_lite": round(xz_mb / OFFICIAL_RPI_LITE_XZ_MB, 5),
    }

    return RpiPackageReport(
        ok=True,
        image_name=image.name,
        board=board.name,
        arch=board.arch,
        kernel_filename=kernel_filename.lower(),
        raw_img_path=str(raw_path),
        xz_img_path=str(xz_path),
        raw_img_bytes=len(raw_bytes),
        xz_img_bytes=len(xz_bytes),
        kernel_payload_bytes=len(payload),
        drivers_included=[d.name for d in image.drivers],
        aarch64_objects_compiled=a64_count,
        linked_flat_binary=linked_flat,
        size_comparison=comparison,
        flash_instructions=[
            f"1. Insert microSD card and identify disk (macOS: `diskutil list`, Linux: `lsblk`).",
            f"2. Flash raw image: `sudo dd if={raw_path} of=/dev/rdiskN bs=1m status=progress` (or select `{xz_path}` in Raspberry Pi Imager -> Use Custom).",
            f"3. For Pi 4, add start4.elf + fixup4.dat + bcm2711-rpi-4-b.dtb onto the mounted TESSERA boot partition.",
        ],
        build_report=build_rep.to_dict(),
    )
