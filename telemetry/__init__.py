"""Agentic friction telemetry and guarded self-improvement proposal engine."""

from telemetry.collector import FrictionEvent, append_event, load_events
from telemetry.analyzer import ImprovementProposal, analyze_friction

__all__ = [
    "FrictionEvent",
    "ImprovementProposal",
    "append_event",
    "load_events",
    "analyze_friction",
]
