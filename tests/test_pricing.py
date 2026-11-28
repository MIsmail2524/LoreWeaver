"""Tests for list prices and the cost-per-turn table."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from LoreWeaver.analysis import cost_rows, cost_summary
from LoreWeaver.pricing import (
    PRICES,
    Price,
    find_price,
    format_usd,
    read_run_model,
    turn_cost,
    unpriced_text,
)


def token_row(system: str, prompt_tokens: int, completion_tokens: int) -> dict[str, Any]:
    return {"system": system, "tokens": [prompt_tokens, completion_tokens]}


def test_every_price_names_an_official_source_and_a_check_date() -> None:
    assert {(price.provider, price.model) for price in PRICES} == {
        ("groq", "openai/gpt-oss-20b"), ("groq", "openai/gpt-oss-120b"),
        ("gemini", "gemini-2.5-flash"), ("gemini", "gemini-2.5-flash-lite"), ("gemini", "gemini-2.5-pro"),
    }
    for price in PRICES:
        assert price.source.startswith("https://")
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", price.checked)
        assert price.input_per_million > 0 and price.output_per_million > 0


def test_turn_cost_for_a_known_price() -> None:
    price: Price = Price("groq", "test-model", 0.15, 0.60, "https://example.org", "2026-11-28")
    assert turn_cost(1_000_000, 0, price) == pytest.approx(0.15)
    assert turn_cost(0, 1_000_000, price) == pytest.approx(0.60)
    assert turn_cost(1000, 100, price) == pytest.approx(0.00021)


def test_price_lookup() -> None:
    assert find_price("openai/gpt-oss-120b").input_per_million == 0.15
    assert find_price("OPENAI/gpt-oss-20b", "groq").output_per_million == 0.30
    assert find_price("models/gemini-2.5-flash", "gemini").model == "gemini-2.5-flash"
    assert find_price("openai/gpt-oss-120b", "gemini") is None  # same model on another host
    assert find_price("stub") is None
    assert find_price(None) is None


def test_unpriced_text() -> None:
    assert unpriced_text("stub") == "n/a (no price for stub)"
    assert unpriced_text(None) == "n/a (no price for unknown model)"
    assert unpriced_text("openai/gpt-oss-120b", "gemini") == "n/a (no price for openai/gpt-oss-120b on gemini)"


def test_usd_formatting_keeps_three_significant_digits() -> None:
    assert format_usd(0.00021) == "0.000210"
    assert format_usd(0.0000375) == "0.0000375"
    assert format_usd(0.315) == "0.315"
    assert format_usd(12.5) == "12.50"
    assert format_usd(0.0) == "0.00"


def test_cost_summary_per_system() -> None:
    rows: list[dict[str, Any]] = [token_row("S1", 1000, 100), token_row("S1", 2000, 200),
                                  token_row("S3", 4000, 400)]
    summary: dict[str, Any] = cost_summary(rows, "openai/gpt-oss-120b", "groq")
    assert summary["unpriced"] is None and summary["price"]["source"].startswith("https://")
    s1: dict[str, Any] = summary["per_system"]["S1"]
    assert s1["turns"] == 2
    assert s1["mean_prompt_tokens"] == 1500 and s1["mean_completion_tokens"] == 150
    assert s1["mean_cost_usd"] == pytest.approx(0.000315)
    assert s1["p95_cost_usd"] == pytest.approx(0.00042)
    assert s1["cost_per_1000_turns_usd"] == pytest.approx(0.315)
    assert "S2" not in summary["per_system"]  # no turns, no row
    assert summary["per_system"]["All"]["turns"] == 3
    table: list[list[str]] = cost_rows(summary)
    assert [line[0] for line in table] == ["S1", "S3", "All"]
    assert table[0] == ["S1", "2", "1500", "150", "0.000315", "0.000420", "0.315"]


def test_unknown_model_gives_n_a_instead_of_crashing() -> None:
    summary: dict[str, Any] = cost_summary([token_row("S2", 500, 50)], "mystery-model", None)
    assert summary["price"] is None
    assert summary["unpriced"] == "n/a (no price for mystery-model)"
    assert "mean_cost_usd" not in summary["per_system"]["S2"]
    table: list[list[str]] = cost_rows(summary)
    assert table[0][:4] == ["S2", "1", "500", "50"]
    assert table[0][4:] == ["n/a (no price for mystery-model)"] * 3
    assert cost_rows(cost_summary([token_row("S1", 1, 1)], None, None))[0][4] == \
        "n/a (no price for unknown model)"


def test_run_model_comes_from_the_config_next_to_the_turns(tmp_path: Path) -> None:
    run_directory: Path = tmp_path / "run"
    run_directory.mkdir()
    (run_directory / "config.json").write_text(json.dumps({"model": "gemini-2.5-flash", "provider": "gemini"}))
    assert read_run_model(run_directory / "turns.jsonl") == ("gemini-2.5-flash", "gemini")
    # Copies under results/ are named <name>_turns[_rescored].jsonl next to <name>_config.json.
    (tmp_path / "verify_x_config.json").write_text(json.dumps({"model": "openai/gpt-oss-120b"}))
    assert read_run_model(tmp_path / "verify_x_turns_rescored.jsonl") == ("openai/gpt-oss-120b", "groq")
    (tmp_path / "stub_config.json").write_text(json.dumps({"model": "stub", "provider": None}))
    assert read_run_model(tmp_path / "stub_turns.jsonl") == ("stub", None)
    assert read_run_model(tmp_path / "elsewhere" / "turns.jsonl") == (None, None)
