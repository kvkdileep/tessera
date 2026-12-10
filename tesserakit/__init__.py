"""TesseraKit: Declarative Yocto-replacement build, capability audit, and sim engine."""

from tesserakit.manifest import BoardSpec, DriverDecl, ImageSpec, load_board, load_image
from tesserakit.graph import ResourceConflict, validate_hardware_graph, diff_capabilities
from tesserakit.agent_mgr import AgentManager, AgentPackage, load_agent_repo
from tesserakit.builder import BuildReport, build_image, simulate_image
from tesserakit.cache import BuildCache, compute_module_key
from tesserakit.cap_pack import estimate_footprint_kb, resolve_full_capabilities
from tesserakit.distro import build_distro_image, ota_switch_and_verify
from tesserakit.distro_loop import run_distro_iteration_loop
from tesserakit.fleet import build_all_targets
from tesserakit.maintainers import load_maintainers, route_changed_files
from tesserakit.packager import PackageReport, check_toolchain_doctor, package_target_image
from tesserakit.pkg_mgr import PackageEntry, PackageManager, load_repo
from tesserakit.qemu_runner import QemuRunResult, build_qemu_command, run_qemu_serial_expect
from tesserakit.reporter import format_build_report
from tesserakit.rpi_flash import RpiPackageReport, package_rpi_image
from tesserakit.scale_bench import run_scale_benchmark, scaffold_driver

__all__ = [
    "BoardSpec",
    "DriverDecl",
    "ImageSpec",
    "ResourceConflict",
    "AgentPackage",
    "AgentManager",
    "BuildReport",
    "BuildCache",
    "PackageReport",
    "PackageEntry",
    "PackageManager",
    "QemuRunResult",
    "RpiPackageReport",
    "load_board",
    "load_image",
    "load_agent_repo",
    "load_repo",
    "load_maintainers",
    "route_changed_files",
    "validate_hardware_graph",
    "diff_capabilities",
    "compute_module_key",
    "resolve_full_capabilities",
    "estimate_footprint_kb",
    "build_image",
    "simulate_image",
    "build_all_targets",
    "build_distro_image",
    "ota_switch_and_verify",
    "run_distro_iteration_loop",
    "package_target_image",
    "check_toolchain_doctor",
    "build_qemu_command",
    "run_qemu_serial_expect",
    "package_rpi_image",
    "format_build_report",
    "scaffold_driver",
    "run_scale_benchmark",
]
