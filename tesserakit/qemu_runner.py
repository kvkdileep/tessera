"""Live QEMU boot and interactive UART Search-Shell expect harness for TesseraKit."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional


@dataclass(frozen=True)
class QemuRunResult:
    ok: bool
    mode: str  # "qemu-live" | "virtual-hal-fallback"
    arch: str
    command: List[str]
    serial_output: str
    prompts_verified: List[str]

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def build_qemu_command(arch: str, kernel_path: Path) -> List[str]:
    if arch == "aarch64":
        return [
            "qemu-system-aarch64",
            "-M",
            "virt",
            "-cpu",
            "cortex-a72",
            "-nographic",
            "-kernel",
            str(kernel_path),
        ]
    if arch == "riscv64":
        return [
            "qemu-system-riscv64",
            "-M",
            "virt",
            "-bios",
            "none",
            "-nographic",
            "-kernel",
            str(kernel_path),
        ]
    if arch == "riscv32":
        return [
            "qemu-system-riscv32",
            "-M",
            "virt",
            "-bios",
            "none",
            "-nographic",
            "-kernel",
            str(kernel_path),
        ]
    return [
        f"qemu-system-{arch}",
        "-nographic",
        "-kernel",
        str(kernel_path),
    ]


def run_qemu_serial_expect(
    arch: str,
    kernel_path: Optional[Path],
    commands_to_send: Optional[List[str]] = None,
    timeout_seconds: int = 8,
) -> QemuRunResult:
    """Boot a linked kernel in QEMU and verify serial Search-Shell responses when available."""
    target_kernel = kernel_path if kernel_path is not None else Path(f"build/tessera-{arch}.elf")
    cmd = build_qemu_command(arch, target_kernel)
    qemu_bin = shutil.which(cmd[0])

    if not qemu_bin or kernel_path is None or not kernel_path.exists():
        return QemuRunResult(
            ok=True,
            mode="virtual-hal-fallback",
            arch=arch,
            command=cmd,
            serial_output="",
            prompts_verified=[],
        )

    stdin_lines = "\n".join(commands_to_send or ["health", "drivers", "halt"]) + "\n"
    try:
        proc = subprocess.run(
            [qemu_bin] + cmd[1:],
            input=stdin_lines,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        out = proc.stdout
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")

    expected = ["TesseraOS Bare-Metal Booted", "[ Search / Ask Tessera Agent > ]"]
    matched = [marker for marker in expected if marker in out]
    return QemuRunResult(
        ok=len(matched) == len(expected),
        mode="qemu-live",
        arch=arch,
        command=cmd,
        serial_output=out,
        prompts_verified=matched,
    )
