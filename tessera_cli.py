"""Unified `tess` CLI for compiler checking, formatting, building, sim, and telemetry."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from telemetry.analyzer import analyze_friction
from telemetry.collector import load_events
from tessera.checker import check_module
from tessera.formatter import format_module
from tessera.parser import ParseError, parse_source
from tesserakit.builder import build_image, simulate_image
from tesserakit.graph import diff_capabilities
from tesserakit.manifest import load_image


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tess",
        description="Tessera agent-native systems language, kernel builder & telemetry CLI",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="Type, capability, and effect check a .tes file")
    p_check.add_argument("file", type=Path)
    p_check.add_argument("--profile", choices=["bare", "rtos", "mobile", "laptop"])
    p_check.add_argument("--diag", choices=["text", "json"], default="text")

    p_fmt = sub.add_parser("fmt", help="Format a .tes file in canonical style")
    p_fmt.add_argument("file", type=Path)
    p_fmt.add_argument("--write", action="store_true", help="Rewrite file in place")

    p_build = sub.add_parser("build", help="Build a TesseraKit image manifest")
    p_build.add_argument("image", type=Path)
    p_build.add_argument("--root", type=Path, default=Path("."))
    p_build.add_argument("--out", type=Path, default=Path("build"))

    p_sim = sub.add_parser("sim", help="Build and simulate an image in Virtual HAL / QEMU")
    p_sim.add_argument("image", type=Path)
    p_sim.add_argument("--root", type=Path, default=Path("."))
    p_sim.add_argument("--out", type=Path, default=Path("build"))

    p_diff = sub.add_parser("diff-caps", help="Audit capability & budget delta between manifests")
    p_diff.add_argument("base", type=Path)
    p_diff.add_argument("candidate", type=Path)

    p_tel = sub.add_parser("telemetry", help="Analyze agent friction JSONL telemetry")
    p_tel.add_argument("log", type=Path)

    args = parser.parse_args(argv)

    if args.cmd == "check":
        return _cmd_check(args.file, args.profile, args.diag)
    if args.cmd == "fmt":
        return _cmd_fmt(args.file, args.write)
    if args.cmd == "build":
        rep = build_image(args.image, root_dir=args.root, out_dir=args.out)
        print(json.dumps(rep.to_dict(), indent=2))
        return 0 if rep.ok else 1
    if args.cmd == "sim":
        res = simulate_image(args.image, root_dir=args.root, out_dir=args.out)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "diff-caps":
        delta = diff_capabilities(load_image(args.base), load_image(args.candidate))
        print(json.dumps(delta, indent=2))
        return 0
    if args.cmd == "telemetry":
        report = analyze_friction(load_events(args.log))
        print(json.dumps(report, indent=2))
        return 0
    return 1


def _cmd_check(path: Path, profile: Optional[str], diag_fmt: str) -> int:
    source = path.read_text(encoding="utf-8")
    try:
        mod = parse_source(source, filename=str(path))
    except ParseError as exc:
        if diag_fmt == "json":
            print(json.dumps({"ok": False, "diagnostics": [exc.diagnostic.to_dict()]}, indent=2))
        else:
            d = exc.diagnostic
            print(f"{d.span.file}:{d.span.line}:{d.span.col}: error[{d.code}]: {d.message}")
        return 1

    res = check_module(mod, target_profile=profile)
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
