"""List prices per million tokens, and the cost of a turn at those prices.

The A3 runs use free-tier API keys, so what they actually cost is $0. The costs
computed here are what the same requests would cost at the providers' published
pay-as-you-go list prices: the cost a paid deployment would see per request.

Each price records the official page it was read from and the date it was
checked. A price that could not be confirmed on an official page is marked
``confirmed=False`` and the cost table says so instead of presenting it as fact.

Token counts come from the API's ``usage`` field of each successful call. A
generation the provider rejects after the fact (Groq ``json_validate_failed``)
returns no usage, so turns with schema failures are slightly under-counted.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

TOKENS_PER_MILLION: int = 1_000_000
DEFAULT_PROVIDER: str = "groq"  # runs logged before B29 have no provider field; they all used Groq

GROQ_SOURCE: str = "https://console.groq.com/docs/models"
GEMINI_SOURCE: str = "https://ai.google.dev/gemini-api/docs/pricing"  # redirects to aistudio.google.com/docs/pricing
CHECKED: str = "2026-11-28"
GEMINI_REROUTE_NOTE: str = (
    "the pricing page says requests to this model are routed to, and billed at the rates of, "
    "a newer model from 2026-12-01; this price holds for runs before that date"
)


@dataclass(frozen=True)
class Price:
    """Pay-as-you-go list price of one model, in USD per million tokens."""
    provider: str
    model: str
    input_per_million: float
    output_per_million: float
    source: str
    checked: str
    confirmed: bool = True
    note: str = ""


PRICES: tuple[Price, ...] = (
    Price("groq", "openai/gpt-oss-20b", 0.075, 0.30, GROQ_SOURCE, CHECKED),
    Price("groq", "openai/gpt-oss-120b", 0.15, 0.60, GROQ_SOURCE, CHECKED),
    Price("gemini", "gemini-2.5-flash", 0.30, 2.50, GEMINI_SOURCE, CHECKED,
          note=f"Standard paid tier, text input; {GEMINI_REROUTE_NOTE}"),
    Price("gemini", "gemini-2.5-flash-lite", 0.10, 0.40, GEMINI_SOURCE, CHECKED,
          note="Standard paid tier, text input"),
    Price("gemini", "gemini-2.5-pro", 1.25, 10.00, GEMINI_SOURCE, CHECKED,
          note="Standard paid tier, prompts of at most 200k tokens (2.50 / 15.00 above that; "
               f"LoreWeaver prompts are about 1k tokens); {GEMINI_REROUTE_NOTE}"),
)


def normalize_model_name(model: str) -> str:
    """Model ids compare case-insensitively; Gemini's ``models/`` prefix is dropped."""
    name: str = model.strip().lower()
    return name.removeprefix("models/")


def find_price(model: str | None, provider: str | None = None) -> Price | None:
    """The list price of a model, or None when the table has none.

    With a provider, the model must be priced for that provider: the same open
    model costs differently on another host.
    """
    if not model:
        return None
    wanted: str = normalize_model_name(model)
    for price in PRICES:
        if price.model != wanted:
            continue
        if provider and provider.strip().lower() != price.provider:
            return None
        return price
    return None


def turn_cost(prompt_tokens: int, completion_tokens: int, price: Price) -> float:
    """USD for one turn: input tokens at the input price plus output tokens at the output price."""
    return (prompt_tokens * price.input_per_million
            + completion_tokens * price.output_per_million) / TOKENS_PER_MILLION


def format_usd(value: float) -> str:
    """Dollars with at least three significant digits and no scientific notation."""
    if value == 0:
        return "0.00"
    exponent: int = math.floor(math.log10(abs(value)))
    decimals: int = max(2, 2 - exponent)
    return f"{value:.{decimals}f}"


def unpriced_text(model: str | None, provider: str | None = None) -> str:
    """Cell text for a model the table has no price for.

    The provider is named only when the table prices the model on another provider.
    """
    if not model:
        return "n/a (no price for unknown model)"
    if provider and find_price(model) is not None:
        return f"n/a (no price for {model} on {provider})"
    return f"n/a (no price for {model})"


def config_candidates(turns_path: Path) -> list[Path]:
    """Where a run's settings may be stored, most specific first.

    A run directory holds ``turns.jsonl`` next to ``config.json``. Copies kept
    under ``results/`` are named ``<name>_turns[...].jsonl`` with ``<name>_config.json``.
    """
    candidates: list[Path] = []
    if "_turns" in turns_path.stem:
        prefix: str = turns_path.stem.split("_turns")[0]
        candidates.append(turns_path.with_name(f"{prefix}_config.json"))
    candidates.append(turns_path.with_name("config.json"))
    return candidates


def read_run_model(turns_path: Path) -> tuple[str | None, str | None]:
    """(model, provider) of the run that wrote ``turns_path``; (None, None) without a config.

    Configs written before B29 have no provider field; those runs all used Groq.
    """
    for candidate in config_candidates(turns_path):
        if not candidate.exists():
            continue
        try:
            config: dict[str, Any] = json.loads(candidate.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        model: str | None = config.get("model")
        if model:
            provider: str | None = config["provider"] if "provider" in config else DEFAULT_PROVIDER
            return model, provider
    return None, None


def price_record(price: Price | None) -> dict[str, Any] | None:
    """A price as plain data, for stats.json."""
    return None if price is None else asdict(price)
