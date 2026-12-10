# AGENTS.md — Contributor Guide for AI Coding Agents

Welcome to **Tessera**. This repository is structured for autonomous AI agents to add drivers, board definitions, and kernel improvements safely.

## Quick Verification Commands
- **Check a module with JSON fixits:**
  `python3 tessera_cli.py check --diag=json drivers/uart_16550.tes`
- **Format canonically before committing:**
  `python3 tessera_cli.py fmt --write <file.tes>`
- **Build & simulate an RTOS or Laptop image:**
  `python3 tessera_cli.py build images/iot_rtos.image.json`
  `python3 tessera_cli.py sim images/laptop_os.image.json`
- **Audit capability/budget changes in your PR:**
  `python3 tessera_cli.py diff-caps images/iot_rtos.image.json <your_pr_image.json>`
- **Run full sanity suite:**
  `python3 -m unittest discover -s tests -v`

## Non-Negotiable Rules for Agents
1. Never bypass `effect(irq_safe, no_alloc)` or introduce raw `trusted_hw` without an explicit `@invariant(...)`.
2. Keep drivers capability-scoped (`cap<MMIO(...)>`); never assume ambient global hardware pointers.
3. Run `python3 -m unittest discover -s tests -v` and `tess fmt` before opening a PR.
