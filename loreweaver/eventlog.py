"""Append-only JSONL event log. Replaying it on the initial world rebuilds state."""
from __future__ import annotations

import json
from pathlib import Path

from .schemas import Event


class EventLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def append(self, event: Event) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(event.model_dump_json() + "\n")
            fh.flush()

    def read(self) -> list[Event]:
        events = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                events.append(Event.model_validate(json.loads(line)))
            except (json.JSONDecodeError, ValueError):
                # D3: no transactions, so a half-written last line is skipped.
                break
        return events
