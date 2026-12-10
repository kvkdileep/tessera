"""Content-Addressed Storage (CAS) incremental artifact cache for TesseraKit."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Optional, Tuple


CACHE_SCHEMA_VERSION = "v1"


def compute_module_key(source_text: str, profile: str, compiler_id: str) -> str:
    h = hashlib.sha256()
    h.update(CACHE_SCHEMA_VERSION.encode("utf-8"))
    h.update(b"\x00")
    h.update(profile.encode("utf-8"))
    h.update(b"\x00")
    h.update(compiler_id.encode("utf-8"))
    h.update(b"\x00")
    h.update(source_text.encode("utf-8"))
    return h.hexdigest()[:32]


class BuildCache:
    """Disk-backed CAS cache storing verified C99 and compiled .o objects by content hash."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def lookup(self, key: str) -> Optional[Tuple[Path, Path]]:
        c_path = self.cache_dir / f"{key}.c"
        o_path = self.cache_dir / f"{key}.o"
        if c_path.exists() and o_path.exists():
            return c_path, o_path
        return None

    def store(self, key: str, c_file: Path, o_file: Path) -> None:
        if c_file.exists() and o_file.exists():
            shutil.copyfile(c_file, self.cache_dir / f"{key}.c")
            shutil.copyfile(o_file, self.cache_dir / f"{key}.o")
