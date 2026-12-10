"""Universal target packager (bootable .img/.img.xz, SBOM, TESSERA.CAP) and toolchain doctor."""

from __future__ import annotations

import hashlib
import json
import lzma
import shutil
import struct
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List

from tesserakit.builder import build_image
from tesserakit.cap_pack import resolve_full_capabilities
from tesserakit.manifest import load_board, load_image
from tesserakit.rpi_flash import build_fat16_mbr_image


@dataclass(frozen=True)
class PackageReport:
    ok: bool
    image_name: str
    profile: str
    arch: str
    capability_pack: str
    raw_img_path: str
    xz_img_path: str
    sbom_path: str
    cap_cert_path: str
    raw_img_bytes: int
    xz_img_bytes: int
    compiled_obj_bytes: int
    drivers_count: int
    modules_count: int
    build_report: Dict[str, object]

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def check_toolchain_doctor() -> Dict[str, object]:
    """Inspect installed compilers, linkers, emulators, and SMT solvers."""
    clang = shutil.which("clang")
    a64_ok = False
    x64_ok = False
    if clang:
        for target, flag_name in (
            ("aarch64-none-elf", "a64"),
            ("x86_64-none-elf", "x64"),
        ):
            proc = subprocess.run(
                [clang, f"--target={target}", "-ffreestanding", "-c", "-x", "c", "/dev/null", "-o", "/dev/null"],
                capture_output=True,
                check=False,
            )
            if flag_name == "a64":
                a64_ok = proc.returncode == 0
            else:
                x64_ok = proc.returncode == 0

    tools = {
        "python3": bool(shutil.which("python3")),
        "clang": bool(clang),
        "clang_aarch64_freestanding": a64_ok,
        "clang_x86_64_freestanding": x64_ok,
        "ld.lld": bool(shutil.which("ld.lld")),
        "llvm-objcopy": bool(shutil.which("llvm-objcopy") or shutil.which("objcopy")),
        "qemu-system-aarch64": bool(shutil.which("qemu-system-aarch64")),
        "qemu-system-riscv64": bool(shutil.which("qemu-system-riscv64")),
        "qemu-system-x86_64": bool(shutil.which("qemu-system-x86_64")),
        "z3": bool(shutil.which("z3")),
    }
    return {
        "ok": tools["python3"] and tools["clang"],
        "tools": tools,
    }


def package_target_image(
    image_path: Path,
    root_dir: Path,
    out_dir: Path,
    cache_dir: Path | None = None,
) -> PackageReport:
    """Build any target with full capabilities and package bootable .img/.img.xz + SBOM + TESSERA.CAP."""
    rep = build_image(
        image_path,
        root_dir=root_dir,
        out_dir=out_dir / "build",
        compile_c=True,
        cache_dir=cache_dir,
    )
    if not rep.ok:
        raise RuntimeError(f"Build failed before packaging {image_path.name}: {rep.errors}")

    raw_image = load_image(image_path)
    board = load_board(root_dir / raw_image.board)
    image = resolve_full_capabilities(raw_image, board, root_dir)

    obj_paths = [Path(p) for p in rep.artifacts if p.endswith(".o")]
    payload = bytearray(f"TESSERA_IMAGE_{image.profile.upper()}_{board.arch.upper()}\n".encode("utf-8"))
    for obj in obj_paths:
        data = obj.read_bytes()
        payload.extend(struct.pack("<I", len(data)))
        payload.extend(data)

    cap_cert = {
        "schema": "tessera.cap.v1",
        "image": image.name,
        "profile": image.profile,
        "arch": board.arch,
        "board": board.name,
        "capability_pack": image.capability_pack,
        "modules": image.modules,
        "drivers": [{"name": d.name, "source": d.source, "caps": d.caps} for d in image.drivers],
        "tcb_blocks": rep.tcb_blocks,
        "quality_grade": rep.static_analysis.get("grade"),
    }
    cap_bytes = json.dumps(cap_cert, indent=2).encode("utf-8")

    sbom_components: List[Dict[str, str]] = []
    for rel in image.modules + [d.source for d in image.drivers] + [image.board]:
        p = root_dir / rel
        if p.exists():
            sbom_components.append({"path": rel, "sha256": _sha256_file(p)})
    sbom = {
        "schema": "tessera.sbom.v1",
        "image": image.name,
        "profile": image.profile,
        "components": sbom_components,
    }
    sbom_bytes = json.dumps(sbom, indent=2).encode("utf-8")

    config_txt = (
        f"# TesseraOS Boot Config ({image.profile}/{board.arch})\n"
        f"profile={image.profile}\n"
        f"arch={board.arch}\n"
        f"capability_pack={image.capability_pack}\n"
        "agent=search_terminal\n"
    ).encode("utf-8")

    cmdline_txt = (
        f"console=serial0,115200 tessera.profile={image.profile} "
        f"tessera.board={board.name} tessera.cap_pack={image.capability_pack}\n"
    ).encode("utf-8")

    kernel_8_3 = "KERNEL.BIN"
    if "rpi5" in board.name:
        kernel_8_3 = "KERN2712.IMG"
    elif "rpi4" in board.name:
        kernel_8_3 = "KERNEL8.IMG"

    raw_img = build_fat16_mbr_image(
        [
            ("CONFIG.TXT", config_txt),
            ("CMDLINE.TXT", cmdline_txt),
            (kernel_8_3, bytes(payload)),
            ("TESSERA.CAP", cap_bytes),
            ("SBOM.JSN", sbom_bytes),
        ]
    )
    xz_img = lzma.compress(raw_img, preset=6)

    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / f"{image.name}.img"
    xz_path = out_dir / f"{image.name}.img.xz"
    sbom_path = out_dir / "sbom.json"
    cap_path = out_dir / "TESSERA.CAP"

    raw_path.write_bytes(raw_img)
    xz_path.write_bytes(xz_img)
    sbom_path.write_bytes(sbom_bytes)
    cap_path.write_bytes(cap_bytes)

    return PackageReport(
        ok=True,
        image_name=image.name,
        profile=image.profile,
        arch=board.arch,
        capability_pack=image.capability_pack,
        raw_img_path=str(raw_path),
        xz_img_path=str(xz_path),
        sbom_path=str(sbom_path),
        cap_cert_path=str(cap_path),
        raw_img_bytes=len(raw_img),
        xz_img_bytes=len(xz_img),
        compiled_obj_bytes=int(rep.size.get("total_obj_bytes", 0)),
        drivers_count=len(image.drivers),
        modules_count=len(image.modules),
        build_report=rep.to_dict(),
    )
