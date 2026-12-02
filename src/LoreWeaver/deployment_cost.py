"""Project the cost of a deployment from measured tokens per turn."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .pricing import PRICES, Price, format_usd, turn_cost
from .runplan import read_rows

TURNS_PER_SESSION: int = 30


def tokens_per_turn(rows: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    """Mean (prompt, completion) tokens per turn for each system."""
    totals: dict[str, list[int]] = {}
    for row in rows:
        prompt_tokens, completion_tokens = row["tokens"]
        entry: list[int] = totals.setdefault(row["system"], [0, 0, 0])
        entry[0] += prompt_tokens
        entry[1] += completion_tokens
        entry[2] += 1
    return {system: (entry[0] / entry[2], entry[1] / entry[2]) for system, entry in sorted(totals.items())}


def projection(rows: list[dict[str, Any]], prices: tuple[Price, ...] = PRICES) -> list[dict[str, Any]]:
    """Cost of 1 000 turns and of one session for every system and priced model."""
    result: list[dict[str, Any]] = []
    for system, (prompt_tokens, completion_tokens) in tokens_per_turn(rows).items():
        for price in prices:
            cost: float = turn_cost(round(prompt_tokens), round(completion_tokens), price)
            result.append({"system": system, "model": f"{price.provider}/{price.model}",
                           "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                           "per_thousand_turns": cost * 1000, "per_session": cost * TURNS_PER_SESSION,
                           "confirmed": price.confirmed})
    return result


def format_projection(entries: list[dict[str, Any]]) -> str:
    lines: list[str] = [
        f"Cost at list prices, measured tokens per turn; a session is {TURNS_PER_SESSION} turns.", "",
        "| System | Model | Prompt tokens | Completion tokens | USD per 1000 turns | USD per session |",
        "|---|---|---|---|---|---|"]
    for entry in entries:
        lines.append(f"| {entry['system']} | {entry['model']} | {entry['prompt_tokens']:.0f} | "
                     f"{entry['completion_tokens']:.0f} | {format_usd(entry['per_thousand_turns'])} | "
                     f"{format_usd(entry['per_session'])} |")
    return "\n".join(lines) + "\n"


def project_run(turns_path: Path) -> str:
    return format_projection(projection(read_rows(turns_path)))
