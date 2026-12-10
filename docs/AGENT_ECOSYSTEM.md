# Agentic Open-Source & Self-Improvement Loop

## Contribution Flow
1. Contributor agents inspect the repo via `AGENTS.md` and run `tess check --diag=json`.
2. Agents plug new drivers/boards into `images/*.image.json` and verify hardware conflict freedom via `tess build` and `tess sim`.
3. Every PR includes a `tess diff-caps` audit showing capability and footprint deltas.

## Telemetry-Driven Self-Improvement (With Immutable Security Constitution)
- Build/test pipelines record anonymized friction telemetry (`diagnostic_code`, `retries`, `used_trusted_hw`, `fixit_applied`) via `telemetry/collector.py`.
- `tess telemetry <log.jsonl>` clusters top failure modes and emits ranked `ImprovementProposal` objects.
- **Hard Guardrail**: Any proposal touching `tcb_verifier`, `cap_rules`, or `proof_checker` sets `requires_human_tcb_signoff = true` and `auto_merge_eligible = false`. Meta-agents may improve diagnostics, docs, and safe stdlib wrappers—never weaken security checks.
