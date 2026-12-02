"""Tests for the deployment cost projection."""
from __future__ import annotations

from pathlib import Path

import pytest

from LoreWeaver.deployment_cost import TURNS_PER_SESSION, projection, tokens_per_turn
from LoreWeaver.pricing import Price
from LoreWeaver.scripts.p9_cost_projection import main

ROWS: list[dict] = [
    {"system": "S1", "tokens": [1000, 100]}, {"system": "S1", "tokens": [3000, 300]},
    {"system": "S2", "tokens": [2000, 200]},
]


def test_tokens_are_averaged_per_system() -> None:
    assert tokens_per_turn(ROWS) == {"S1": (2000.0, 200.0), "S2": (2000.0, 200.0)}


def test_projection_scales_a_turn_to_thousand_turns_and_sessions() -> None:
    price: Price = Price("test", "model", 1.0, 2.0, "none", "2026-01-01")
    entries = projection(ROWS, (price,))
    cost: float = (2000 * 1.0 + 200 * 2.0) / 1_000_000
    assert entries[0]["per_thousand_turns"] == pytest.approx(cost * 1000)
    assert entries[0]["per_session"] == pytest.approx(cost * TURNS_PER_SESSION)


def test_command_writes_the_table(tmp_path: Path) -> None:
    turns: Path = tmp_path / "turns.jsonl"
    turns.write_text('{"system": "S1", "tokens": [1000, 100]}\n')
    assert main(["--turns", str(turns), "--out", str(tmp_path / "cost.md")]) == 0
    assert "| S1 | groq/openai/gpt-oss-20b |" in (tmp_path / "cost.md").read_text()
