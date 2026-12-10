"""TesseraKit: Declarative Yocto-replacement build, capability audit, and sim engine."""

from tesserakit.manifest import BoardSpec, DriverDecl, ImageSpec, load_board, load_image
from tesserakit.graph import ResourceConflict, validate_hardware_graph, diff_capabilities
from tesserakit.builder import BuildReport, build_image, simulate_image

__all__ = [
    "BoardSpec",
    "DriverDecl",
    "ImageSpec",
    "ResourceConflict",
    "BuildReport",
    "load_board",
    "load_image",
    "validate_hardware_graph",
    "diff_capabilities",
    "build_image",
    "simulate_image",
]
