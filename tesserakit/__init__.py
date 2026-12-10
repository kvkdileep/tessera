"""TesseraKit: Declarative Yocto-replacement build, capability audit, and sim engine."""

from tesserakit.manifest import BoardSpec, DriverDecl, ImageSpec, load_board, load_image
from tesserakit.graph import ResourceConflict, validate_hardware_graph, diff_capabilities
from tesserakit.builder import BuildReport, build_image, simulate_image
from tesserakit.reporter import format_build_report
from tesserakit.rpi_flash import RpiPackageReport, package_rpi_image

__all__ = [
    "BoardSpec",
    "DriverDecl",
    "ImageSpec",
    "ResourceConflict",
    "BuildReport",
    "RpiPackageReport",
    "load_board",
    "load_image",
    "validate_hardware_graph",
    "diff_capabilities",
    "build_image",
    "simulate_image",
    "package_rpi_image",
    "format_build_report",
]
