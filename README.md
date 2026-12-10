# Tessera

**Tessera** is an agent-native, capability-secure systems programming language (`.tes`), multi-profile OS/RTOS/Firmware kernel substrate (**TesseraCore**), and declarative, emulator-first build system (**TesseraKit**).

## Repository Layout
- `tessera/` — Compiler frontend: lexer, recursive-descent parser, effect/capability/WCET/TCB verifier with machine-applicable JSON `fixit`s, canonical formatter, and freestanding C99 backend.
- `tesserakit/` — Declarative Yocto-replacement image builder: board/driver manifest loader, MMIO/IRQ conflict detector, `diff-caps` privilege auditor, `clang` C99 compiler check, and Virtual HAL / QEMU simulation runner.
- `telemetry/` — Contributor-agent friction telemetry collector and guarded self-improvement proposal analyzer.
- `kernel/`, `drivers/`, `boards/`, `images/` — Shared multi-profile starter kernel and drivers compiling across `bare`, `rtos`, `mobile`, and `laptop`.
- `docs/` & `AGENTS.md` — Language specification, kernel architecture, and agent contribution guide.
- `tests/` — Automated sanity test suite.

## Quickstart (Zero External Dependencies)
```bash
# 1. Run full sanity suite
python3 -m unittest discover -s tests -v

# 2. Check a Tessera driver with structured JSON diagnostics
python3 tessera_cli.py check --diag=json drivers/uart_16550.tes

# 3. Build & simulate RTOS and Laptop profiles from the same driver base
python3 tessera_cli.py sim images/iot_rtos.image.json
python3 tessera_cli.py sim images/laptop_os.image.json
```
