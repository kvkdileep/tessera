"""Busybox-style POSIX userland commands executing over TesseraOS capabilities."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from init.manager import ServiceSupervisor
from os_agent.auth import AgentSession
from tesserakit.manifest import BoardSpec, ImageSpec


COREUTIL_COMMANDS = {
    "uname": ["sys.inspect"],
    "whoami": ["sys.inspect"],
    "ls": ["disk.inspect"],
    "cat": ["disk.inspect"],
    "df": ["disk.inspect"],
    "ps": ["sys.inspect"],
    "dmesg": ["sys.inspect"],
    "ip": ["net.status"],
    "service": ["sys.inspect"],
}


def parse_coreutil_req_caps(command_line: str) -> Optional[Tuple[str, List[str], List[str]]]:
    parts = command_line.strip().split()
    if not parts:
        return None
    cmd = parts[0].lower()
    if cmd not in COREUTIL_COMMANDS:
        return None
    return cmd, parts[1:], list(COREUTIL_COMMANDS[cmd])


def run_coreutil(
    cmd: str,
    args: List[str],
    session: AgentSession,
    root_dir: Path,
    board: BoardSpec,
    image: ImageSpec,
    supervisor: ServiceSupervisor,
) -> Tuple[bool, str, Dict[str, object], Optional[str]]:
    if cmd == "uname":
        full = f"TesseraOS {image.name} 1.0.0-tessera {board.arch} ({image.profile}) TesseraCore"
        return True, full, {"uname": full, "arch": board.arch, "profile": image.profile}, None

    if cmd == "whoami":
        return (
            True,
            session.peer_id,
            {"peer_id": session.peer_id, "caps": sorted(session.caps)},
            None,
        )

    if cmd == "ls":
        rel = args[0].lstrip("/") if args else ""
        target = (root_dir / rel).resolve()
        try:
            target.relative_to(root_dir.resolve())
        except ValueError:
            return False, "Access outside rootfs denied", {}, "EACCES"
        if not target.exists():
            return False, f"No such file or directory: {rel}", {}, "ENOENT"
        if target.is_dir():
            entries = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir() if not p.name.startswith("."))
            return True, f"{len(entries)} entries in /{rel}", {"path": f"/{rel}", "entries": entries}, None
        return True, target.name, {"path": f"/{rel}", "size_bytes": target.stat().st_size}, None

    if cmd == "cat":
        if not args:
            return False, "Usage: cat <path>", {}, "EINVAL"
        rel = args[0].lstrip("/")
        target = (root_dir / rel).resolve()
        try:
            target.relative_to(root_dir.resolve())
        except ValueError:
            return False, "Access outside rootfs denied", {}, "EACCES"
        if not target.is_file():
            return False, f"File not found: {rel}", {}, "ENOENT"
        text = target.read_text(encoding="utf-8", errors="replace")[:2048]
        return True, f"Read {len(text)} chars from {rel}", {"path": rel, "content": text}, None

    if cmd == "df":
        return (
            True,
            f"Flash budget {image.max_flash_kb} KB | RAM {image.max_ram_kb} KB on {board.name}",
            {
                "board": board.name,
                "board_flash_kb": board.flash_kb,
                "board_ram_kb": board.ram_kb,
                "image_max_flash_kb": image.max_flash_kb,
                "image_max_ram_kb": image.max_ram_kb,
            },
            None,
        )

    if cmd == "ps":
        summary = supervisor.summary()
        return (
            True,
            f"{summary['active_services']}/{summary['total_services']} services active",
            summary,
            None,
        )

    if cmd == "dmesg":
        msgs = [
            f"[0.000] TesseraCore booting {image.name} [{image.profile}/{board.arch}]",
            f"[0.002] Capabilities verified for {len(image.drivers)} drivers on {board.name}",
            f"[0.004] Init supervisor active ({supervisor.summary()['active_services']} units)",
        ]
        return True, "\n".join(msgs), {"dmesg": msgs}, None

    if cmd == "ip":
        nics = [d.name for d in image.drivers if "net" in d.source or "nic" in d.source]
        return (
            True,
            f"Interfaces: {nics or ['lo']} (127.0.0.1/8)",
            {"interfaces": nics, "loopback": "127.0.0.1/8"},
            None,
        )

    if cmd == "service":
        sub = args[0] if args else "status"
        if sub == "boot":
            order = supervisor.boot_all()
            return True, f"Booted {len(order)} services", {"boot_order": order, **supervisor.summary()}, None
        return True, "Service supervisor status", supervisor.summary(), None

    return False, f"Unknown command '{cmd}'", {}, "ENOENT"
