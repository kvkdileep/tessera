# Tessera

**Tessera** is an agent-native, capability-secure systems programming language (`.tes`), multi-profile OS/RTOS/Firmware/Server kernel substrate (**TesseraCore**), declarative build system (**TesseraKit**), and boot-time **OS Agent Search Terminal**.

> **Why Tessera?** Read [VISION.md](VISION.md) to learn the project's intent and how humans and AI agents can contribute.

## Repository Layout
- `tessera/` — Compiler frontend: lexer, parser, effect/capability/WCET/TCB verifier with machine-applicable JSON `fixit`s, canonical formatter, and freestanding C99 backend.
- `tesserakit/` — Declarative Yocto-replacement image builder: board/driver manifest loader, MMIO/IRQ conflict detector, `diff-caps` privilege auditor, `clang` C99 compiler check, and Virtual HAL / QEMU simulation runner.
- `os_agent/` — Minimalist Google-search-style boot terminal + HMAC capability-scoped Agent-to-OS-Agent (A2A) HTTP/JSON gateway.
- `telemetry/` — Contributor-agent friction telemetry collector and guarded self-improvement proposal analyzer.
- `kernel/`, `drivers/`, `boards/`, `images/` — Complete multi-profile driver & board matrix across `bare`, `rtos`, `mobile`, `laptop`, and `server`.
- `docs/` & `AGENTS.md` — Language specification, kernel architecture, OS Agent terminal design, and agent contribution guide.
- `tests/` — Automated sanity test suite.

## Quickstart (Zero External Dependencies)
```bash
# 1. Run full sanity suite
python3 -m unittest discover -s tests -v

# 2. Build & simulate across all form factors
python3 tessera_cli.py sim images/firmware_bare.image.json
python3 tessera_cli.py sim images/iot_rtos.image.json
python3 tessera_cli.py sim images/mobile_os.image.json
python3 tessera_cli.py sim images/laptop_os.image.json
python3 tessera_cli.py sim images/server_os.image.json

# 3. Boot into the minimalist OS Agent Search Terminal
python3 tessera_cli.py boot images/laptop_os.image.json

# 4. Mint a scoped capability token & start the A2A OS Agent gateway
python3 tessera_cli.py agent-token --peer ops-agent --caps sys.inspect,drv.list
python3 tessera_cli.py agent-serve images/server_os.image.json --port 7355

# 5. Build a flashable Raspberry Pi 4 / Pi 5 image (see README_RASPBERRY_PI.md)
python3 tessera_cli.py flash-rpi images/rpi5_os.image.json --out build/rpi5
```

For full Raspberry Pi build & flashing instructions, see [README_RASPBERRY_PI.md](README_RASPBERRY_PI.md).
For commit-by-commit changes and push history, see [RELEASE_NOTES.md](RELEASE_NOTES.md).
