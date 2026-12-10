"""Structured JSONL collector for contributor-agent friction telemetry."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List


@dataclass(frozen=True)
class FrictionEvent:
    agent_id: str
    task_kind: str  # e.g. "driver", "board", "kernel"
    diagnostic_code: str
    retries: int
    used_trusted_hw: bool
    fixit_applied: bool
    resolved: bool

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)


def append_event(log_path: Path, event: FrictionEvent) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(event.to_json() + "\n")


def load_events(log_path: Path) -> List[FrictionEvent]:
    if not log_path.exists():
        return []
    events: List[FrictionEvent] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        data = json.loads(line)
        events.append(FrictionEvent(**data))
    return events
