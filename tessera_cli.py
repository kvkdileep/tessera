"""Unified `tess` CLI for checking, formatting, building, sim, boot Agent terminal, and telemetry."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from init.manager import ServiceSupervisor
from os_agent.auth import ALL_AGENT_CAPS, TokenAuthority
from os_agent.mcp import TesseraMCPServer
from os_agent.runtime import OSAgentRuntime
from os_agent.server import start_agent_server
from os_agent.terminal import run_boot_terminal
from telemetry.analyzer import analyze_friction
from telemetry.collector import FrictionEvent, append_event, load_events
from telemetry.evolver import synthesize_evolution
from tessera.checker import check_module
from tessera.formatter import format_module
from tessera.parser import ParseError, parse_source
from tesserakit.agent_mgr import AgentManager
from tesserakit.builder import build_image, simulate_image
from tesserakit.distro import build_distro_image
from tesserakit.distro_loop import run_distro_iteration_loop
from tesserakit.fleet import build_all_targets
from tesserakit.graph import diff_capabilities
from tesserakit.maintainers import route_changed_files
from tesserakit.manifest import load_image
from tesserakit.packager import check_toolchain_doctor, package_target_image
from tesserakit.pkg_mgr import PackageManager
from tesserakit.reporter import format_build_report
from tesserakit.rpi_flash import package_rpi_image
from tesserakit.scale_bench import run_scale_benchmark, scaffold_driver


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tess",
        description="Tessera agent-native systems language, kernel builder & OS Agent CLI",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="Type, capability, and effect check a .tes file")
    p_check.add_argument("file", type=Path)
    p_check.add_argument("--profile", choices=["bare", "rtos", "mobile", "laptop", "server"])
    p_check.add_argument("--diag", choices=["text", "json"], default="text")
    p_check.add_argument("--no-telemetry", action="store_true")

    p_fmt = sub.add_parser("fmt", help="Format a .tes file in canonical style")
    p_fmt.add_argument("file", type=Path)
    p_fmt.add_argument("--write", action="store_true", help="Rewrite file in place")

    p_build = sub.add_parser("build", help="Build a TesseraKit image manifest with full analytics report")
    p_build.add_argument("image", type=Path)
    p_build.add_argument("--root", type=Path, default=Path("."))
    p_build.add_argument("--out", type=Path, default=Path("build"))
    p_build.add_argument("--format", choices=["summary", "json", "both"], default="summary")
    p_build.add_argument("--no-cache", action="store_true")
    p_build.add_argument("--package", action="store_true", help="Also emit bootable .img/.img.xz, SBOM, and TESSERA.CAP")

    p_all = sub.add_parser("build-all", help="Build every target image with full capabilities")
    p_all.add_argument("--root", type=Path, default=Path("."))
    p_all.add_argument("--out", type=Path, default=Path("build/fleet"))
    p_all.add_argument("--package", action="store_true", help="Package .img/.img.xz + SBOM for every target")

    sub.add_parser("doctor", help="Inspect installed compilers, linkers, emulators, and SMT solvers")

    p_sim = sub.add_parser("sim", help="Build and simulate an image in Virtual HAL / QEMU")
    p_sim.add_argument("image", type=Path)
    p_sim.add_argument("--root", type=Path, default=Path("."))
    p_sim.add_argument("--out", type=Path, default=Path("build"))

    p_rpi = sub.add_parser("flash-rpi", help="Package a flashable Raspberry Pi .img/.img.xz and compare vs Official RPi OS")
    p_rpi.add_argument("image", type=Path)
    p_rpi.add_argument("--root", type=Path, default=Path("."))
    p_rpi.add_argument("--out", type=Path, default=Path("build/rpi"))

    p_boot = sub.add_parser("boot", help="Boot an image into the OS Agent Search Terminal")
    p_boot.add_argument("image", type=Path)
    p_boot.add_argument("--root", type=Path, default=Path("."))
    p_boot.add_argument("--query", type=str, default=None, help="Run one query non-interactively")

    p_serve = sub.add_parser("agent-serve", help="Start authenticated A2A OS Agent HTTP/JSON daemon")
    p_serve.add_argument("image", type=Path)
    p_serve.add_argument("--root", type=Path, default=Path("."))
    p_serve.add_argument("--host", type=str, default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=7355)
    p_serve.add_argument("--secret", type=str, default="tessera-dev-secret")

    p_tok = sub.add_parser("agent-token", help="Mint a capability-scoped token for an external agent")
    p_tok.add_argument("--peer", required=True, type=str)
    p_tok.add_argument("--caps", required=True, type=str, help="Comma-separated capabilities")
    p_tok.add_argument("--ttl", type=int, default=3600)
    p_tok.add_argument("--secret", type=str, default="tessera-dev-secret")

    p_diff = sub.add_parser("diff-caps", help="Audit capability & budget delta between manifests")
    p_diff.add_argument("base", type=Path)
    p_diff.add_argument("candidate", type=Path)

    p_tel = sub.add_parser("telemetry", help="Analyze agent friction JSONL telemetry")
    p_tel.add_argument("log", type=Path)

    p_evolve = sub.add_parser("evolve", help="Synthesize guarded self-improvement patches from telemetry & build reports")
    p_evolve.add_argument("--root", type=Path, default=Path("."))
    p_evolve.add_argument("--log", type=Path, default=Path(".tessera-cache/friction.jsonl"))
    p_evolve.add_argument("--report", type=Path, default=None)
    p_evolve.add_argument("--apply", action="store_true", help="Apply non-TCB safe optimizations and verify canary")
    p_evolve.add_argument("--branch", action="store_true", help="Commit safe non-TCB patches onto an evolve/* git branch")
    p_evolve.add_argument("--no-canary", action="store_true")

    p_mcp = sub.add_parser("mcp-serve", help="Run stdio Model Context Protocol (MCP) server for AI agents")
    p_mcp.add_argument("--root", type=Path, default=Path("."))
    p_mcp.add_argument("--secret", type=str, default="tessera-dev-secret")

    p_maint = sub.add_parser("maintainers", help="Route changed files to owning subsystems and required checks")
    p_maint.add_argument("files", nargs="+")
    p_maint.add_argument("--root", type=Path, default=Path("."))

    p_newdrv = sub.add_parser("new-driver", help="Scaffold a canonical capability-scoped driver skeleton")
    p_newdrv.add_argument("name", type=str)
    p_newdrv.add_argument("--mmio", required=True, type=str)
    p_newdrv.add_argument("--write", type=Path, default=None)

    p_bench = sub.add_parser("scale-bench", help="Benchmark O(changed) incremental CAS rebuilds across N drivers")
    p_bench.add_argument("--root", type=Path, default=Path("."))
    p_bench.add_argument("--drivers", type=int, default=40)

    p_svc = sub.add_parser("service", help="Inspect or boot TesseraOS init services")
    p_svc.add_argument("action", choices=["list", "boot", "status"])
    p_svc.add_argument("--root", type=Path, default=Path("."))

    p_pkg = sub.add_parser("pkg", help="Manage signed TesseraOS packages and atomic generations")
    p_pkg.add_argument("action", choices=["search", "list", "install", "remove", "rollback"])
    p_pkg.add_argument("target", nargs="?", default="")
    p_pkg.add_argument("--root", type=Path, default=Path("."))
    p_pkg.add_argument("--state", type=Path, default=Path(".tessera-cache/pkgdb"))

    p_agent = sub.add_parser("agent", help="Agent Manager: install agents/plugins and provision secure OS API tokens")
    p_agent.add_argument("action", choices=["search", "list", "install", "remove", "rollback"])
    p_agent.add_argument("target", nargs="?", default="")
    p_agent.add_argument("--root", type=Path, default=Path("."))
    p_agent.add_argument("--state", type=Path, default=Path(".tessera-cache/agents"))
    p_agent.add_argument("--secret", type=str, default="tessera-dev-secret")

    p_db = sub.add_parser("distro-build", help="Build full distribution image with init services, pkgdb, and A/B OTA slots")
    p_db.add_argument("image", type=Path)
    p_db.add_argument("--root", type=Path, default=Path("."))
    p_db.add_argument("--out", type=Path, default=Path("build/distro"))

    p_dl = sub.add_parser("distro-loop", help="Run iterative Linux-distro readiness verification loop")
    p_dl.add_argument("image", type=Path)
    p_dl.add_argument("--root", type=Path, default=Path("."))
    p_dl.add_argument("--out", type=Path, default=Path("build/distro_loop"))

    args = parser.parse_args(argv)

    if args.cmd == "check":
        return _cmd_check(args.file, args.profile, args.diag, no_telemetry=args.no_telemetry)
    if args.cmd == "fmt":
        return _cmd_fmt(args.file, args.write)
    if args.cmd == "build":
        cache_dir = None if args.no_cache else (args.root / ".tessera-cache" / "cas")
        if args.package:
            pkg = package_target_image(args.image, root_dir=args.root, out_dir=args.out, cache_dir=cache_dir)
            print(json.dumps(pkg.to_dict(), indent=2))
            return 0 if pkg.ok else 1
        rep = build_image(args.image, root_dir=args.root, out_dir=args.out, cache_dir=cache_dir)
        if args.format == "json":
            print(json.dumps(rep.to_dict(), indent=2))
        elif args.format == "both":
            print(format_build_report(rep))
            print(json.dumps(rep.to_dict(), indent=2))
        else:
            print(format_build_report(rep))
        return 0 if rep.ok else 1
    if args.cmd == "build-all":
        res = build_all_targets(root_dir=args.root, out_dir=args.out, package_all=args.package)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "doctor":
        doc = check_toolchain_doctor()
        print(json.dumps(doc, indent=2))
        return 0 if doc["ok"] else 1
    if args.cmd == "sim":
        res = simulate_image(args.image, root_dir=args.root, out_dir=args.out)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "flash-rpi":
        rep = package_rpi_image(args.image, root_dir=args.root, out_dir=args.out)
        print(json.dumps(rep.to_dict(), indent=2))
        return 0 if rep.ok else 1
    if args.cmd == "boot":
        runtime = OSAgentRuntime(args.image, root_dir=args.root)
        authority = TokenAuthority()
        return run_boot_terminal(runtime, authority=authority, initial_query=args.query)
    if args.cmd == "agent-serve":
        runtime = OSAgentRuntime(args.image, root_dir=args.root)
        authority = TokenAuthority(secret=args.secret.encode("utf-8"))
        am = AgentManager(
            args.root / "pkg" / "agents_repo.json",
            state_dir=args.root / ".tessera-cache" / "agents",
            root_dir=args.root,
            authority=authority,
        )
        server, bound_port = start_agent_server(
            runtime, authority, host=args.host, port=args.port, agent_manager=am
        )
        print(f"TesseraOS A2A Agent listening on http://{args.host}:{bound_port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.shutdown()
        return 0
    if args.cmd == "agent-token":
        caps = [c.strip() for c in args.caps.split(",") if c.strip()]
        invalid = [c for c in caps if c != "*" and c not in ALL_AGENT_CAPS]
        if invalid:
            print(f"Unknown capabilities: {invalid}. Valid: {sorted(ALL_AGENT_CAPS)}", file=sys.stderr)
            return 1
        authority = TokenAuthority(secret=args.secret.encode("utf-8"))
        print(authority.mint(peer_id=args.peer, caps=caps, ttl_seconds=args.ttl))
        return 0
    if args.cmd == "diff-caps":
        delta = diff_capabilities(load_image(args.base), load_image(args.candidate))
        print(json.dumps(delta, indent=2))
        return 0
    if args.cmd == "telemetry":
        report = analyze_friction(load_events(args.log))
        print(json.dumps(report, indent=2))
        return 0
    if args.cmd == "evolve":
        res = synthesize_evolution(
            root_dir=args.root,
            friction_log=args.log,
            build_report_path=args.report,
            apply_safe=args.apply,
            run_canary=not args.no_canary,
            branch_mode=args.branch,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "mcp-serve":
        authority = TokenAuthority(secret=args.secret.encode("utf-8"))
        TesseraMCPServer(root_dir=args.root, authority=authority).serve_stdio()
        return 0
    if args.cmd == "maintainers":
        res = route_changed_files(args.root / "MAINTAINERS.json", args.files)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "new-driver":
        src = scaffold_driver(args.name, mmio_region=args.mmio)
        if args.write is not None:
            args.write.parent.mkdir(parents=True, exist_ok=True)
            args.write.write_text(src, encoding="utf-8")
        else:
            sys.stdout.write(src)
        return 0
    if args.cmd == "scale-bench":
        res = run_scale_benchmark(root_dir=args.root, num_drivers=args.drivers)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "service":
        sup = ServiceSupervisor(args.root / "services")
        if args.action == "boot":
            order = sup.boot_all()
            print(json.dumps({"boot_order": order, **sup.summary()}, indent=2))
        else:
            print(json.dumps(sup.summary(), indent=2))
        return 0
    if args.cmd == "pkg":
        pm = PackageManager(args.root / "pkg" / "repo.json", state_dir=args.state, root_dir=args.root)
        if args.action == "search":
            print(json.dumps({"packages": pm.search(args.target)}, indent=2))
            return 0
        if args.action == "list":
            print(json.dumps(pm.list_installed(), indent=2))
            return 0
        if args.action == "install":
            res = pm.install(args.target)
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
        if args.action == "remove":
            res = pm.remove(args.target)
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
        if args.action == "rollback":
            gen = int(args.target) if args.target.isdigit() else None
            res = pm.rollback(gen)
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
    if args.cmd == "agent":
        authority = TokenAuthority(secret=args.secret.encode("utf-8"))
        am = AgentManager(
            args.root / "pkg" / "agents_repo.json",
            state_dir=args.state,
            root_dir=args.root,
            authority=authority,
        )
        if args.action == "search":
            print(json.dumps({"agents": am.search(args.target)}, indent=2))
            return 0
        if args.action == "list":
            print(json.dumps(am.list_installed(), indent=2))
            return 0
        if args.action == "install":
            res = am.install_agent(args.target)
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
        if args.action == "remove":
            res = am.remove_agent(args.target)
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
        if args.action == "rollback":
            gen = int(args.target) if args.target.isdigit() else None
            res = am.rollback(gen)
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
    if args.cmd == "distro-build":
        res = build_distro_image(args.image, root_dir=args.root, out_dir=args.out)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "distro-loop":
        res = run_distro_iteration_loop(args.image, root_dir=args.root, out_dir=args.out)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    return 1


def _cmd_check(path: Path, profile: Optional[str], diag_fmt: str, no_telemetry: bool = False) -> int:
    source = path.read_text(encoding="utf-8")
    try:
        mod = parse_source(source, filename=str(path))
    except ParseError as exc:
        if not no_telemetry:
            append_event(
                Path(".tessera-cache/friction.jsonl"),
                FrictionEvent("cli-agent", "check", exc.diagnostic.code, 1, False, False, False),
            )
        if diag_fmt == "json":
            print(json.dumps({"ok": False, "diagnostics": [exc.diagnostic.to_dict()]}, indent=2))
        else:
            d = exc.diagnostic
            print(f"{d.span.file}:{d.span.line}:{d.span.col}: error[{d.code}]: {d.message}")
        return 1

    res = check_module(mod, target_profile=profile)
    if not no_telemetry and not res.ok:
        for d in res.diagnostics:
            if d.severity == "error":
                append_event(
                    Path(".tessera-cache/friction.jsonl"),
                    FrictionEvent(
                        "cli-agent",
                        "check",
                        d.code,
                        1,
                        "trusted_hw" in d.message,
                        bool(d.fixits),
                        False,
                    ),
                )
    if diag_fmt == "json":
        print(json.dumps(res.to_dict(), indent=2))
    else:
        for d in res.diagnostics:
            print(f"{d.span.file}:{d.span.line}:{d.span.col}: {d.severity}[{d.code}]: {d.message}")
            if d.hint:
                print(f"  hint: {d.hint}")
        if res.ok:
            print(f"ok: {mod.name} ({res.functions_checked} functions, {res.tcb_blocks} trusted_hw blocks)")
    return 0 if res.ok else 1


def _cmd_fmt(path: Path, write: bool) -> int:
    mod = parse_source(path.read_text(encoding="utf-8"), filename=str(path))
    formatted = format_module(mod)
    if write:
        path.write_text(formatted, encoding="utf-8")
    else:
        sys.stdout.write(formatted)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
