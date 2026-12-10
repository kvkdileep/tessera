"""Agentic friction telemetry and guarded self-improvement proposal engine."""

from telemetry.collector import FrictionEvent, append_event, load_events
from telemetry.analyzer import ImprovementProposal, analyze_friction
from telemetry.evolver import EvolvePatch, synthesize_evolution

__all__ = [
    "FrictionEvent",
    "ImprovementProposal",
    "EvolvePatch",
    "append_event",
    "load_events",
    "analyze_friction",
    "synthesize_evolution",
]
