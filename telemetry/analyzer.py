"""Meta-analysis engine that clusters agent friction into guarded improvement proposals."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from typing import Dict, List

from telemetry.collector import FrictionEvent


# Any proposal touching TCB/verifier soundness cannot be auto-merged by meta-agents.
TCB_SENSITIVE_CATEGORIES = {"tcb_verifier", "cap_rules", "proof_checker"}


@dataclass(frozen=True)
class ImprovementProposal:
    proposal_id: str
    category: str  # "compiler_fixit" | "safe_stdlib" | "build_template" | "tcb_verifier"
    diagnostic_code: str
    occurrences: int
    avg_retries: float
    trusted_hw_rate: float
    recommendation: str
    requires_human_tcb_signoff: bool
    auto_merge_eligible: bool

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _classify_proposal(code: str, trusted_hw_rate: float) -> tuple[str, str]:
    if code.startswith("E4"):
        return (
            "tcb_verifier",
            "Add safe DMA/MMIO register wrapper primitives so drivers avoid raw trusted_hw blocks without relaxing @invariant rules.",
        )
    if code.startswith("E3"):
        return (
            "safe_stdlib",
            "Expose static pool-backed helpers and clearer effect-propagation fixits for real-time/irq_safe handlers.",
        )
    if code.startswith("E2"):
        return (
            "compiler_fixit",
            "Generate one-click cap_decl manifest fixits and capability parameter scaffolding.",
        )
    if trusted_hw_rate > 0.35:
        return (
            "safe_stdlib",
            "Synthesize safe zero-copy ring/MMIO abstraction to eliminate recurring trusted_hw escapes.",
        )
    return (
        "build_template",
        "Improve TesseraKit driver/board templates and JSON diagnostics.",
    )


def analyze_friction(events: List[FrictionEvent]) -> Dict[str, object]:
    """Cluster friction telemetry and emit ranked, security-guarded improvement proposals."""
    if not events:
        return {
            "total_events": 0,
            "pass_at_1_rate": 1.0,
            "proposals": [],
        }

    grouped: Dict[str, List[FrictionEvent]] = defaultdict(list)
    first_try_passes = 0
    for ev in events:
        grouped[ev.diagnostic_code].append(ev)
        if ev.resolved and ev.retries == 0:
            first_try_passes += 1

    counts = Counter({code: len(items) for code, items in grouped.items()})
    proposals: List[ImprovementProposal] = []

    for idx, (code, occ) in enumerate(counts.most_common(), start=1):
        items = grouped[code]
        avg_retries = sum(e.retries for e in items) / occ
        trusted_rate = sum(1 for e in items if e.used_trusted_hw) / occ
        category, recommendation = _classify_proposal(code, trusted_rate)
        tcb_sensitive = category in TCB_SENSITIVE_CATEGORIES
        proposals.append(
            ImprovementProposal(
                proposal_id=f"PROP-{idx:03d}",
                category=category,
                diagnostic_code=code,
                occurrences=occ,
                avg_retries=round(avg_retries, 2),
                trusted_hw_rate=round(trusted_rate, 2),
                recommendation=recommendation,
                requires_human_tcb_signoff=tcb_sensitive,
                auto_merge_eligible=not tcb_sensitive,
            )
        )

    return {
        "total_events": len(events),
        "pass_at_1_rate": round(first_try_passes / len(events), 3),
        "proposals": [p.to_dict() for p in proposals],
    }
