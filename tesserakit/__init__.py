"""TesseraKit: Declarative Yocto-replacement build, capability audit, and sim engine."""

from tesserakit.manifest import BoardSpec, DriverDecl, ImageSpec, load_board, load_image
from tesserakit.graph import ResourceConflict, validate_hardware_graph, diff_capabilities
from tesserakit.builder import BuildReport, build_image, simulate_image
from tesserakit.cache import BuildCache, compute_module_key
from tesserakit.maintainers import load_maintainers, route_changed_files
from tesserakit.qemu_runner import QemuRunResult, build_qemu_command, run_qemu_serial_expect
from tesserakit.reporter import format_build_report
from tesserakit.rpi_flash import RpiPackageReport, package_rpi_image
from tesserakit.scale_bench import run_scale_benchmark, scaffold_driver

__all__ = [
    "BoardSpec",
    "DriverDecl",
    "ImageSpec",
    "ResourceConflict",
    "BuildReport",
    "BuildCache",
    "QemuRunResult",
    "RpiPackageReport",
    "load_board",
    "load_image",
    "load_maintainers",
    "route_changed_files",
    "validate_hardware_graph",
    "diff_capabilities",
    "compute_module_key",
    "build_image",
    "simulate_image",
    "build_qemu_command",
    "run_qemu_serial_expect",
    "package_rpi_image",
    "format_build_report",
    "scaffold_driver",
    "run_scale_benchmark",
]
