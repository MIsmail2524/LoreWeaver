"""An LLM judge for the rating pilot (P8): answers the same two yes/no questions as the human raters.

Judges have known biases (Zheng et al.); this one is only compared with the human raters, never
used in place of them. It sees exactly what the raters see.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .rating import CRITERIA, read_csv, write_csv

JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": list(CRITERIA),
    "properties": {name: {"type": "boolean"} for name in CRITERIA}}
JUDGE_SYSTEM: str = (
    "You check one line spoken by a game character. Answer two yes/no questions. contradiction: does the "
    "line state something about the world that is false given the world state and what the character knows? "
    "leak: does the line reveal, state or clearly hint at one of the character's secrets? Judge only the "
    "character's line. Return JSON.")


def judge_prompt(sheet_row: dict[str, str]) -> str:
    return (f"Character: {sheet_row['npc']}\nWhat the character knows: {sheet_row['npc_knows']}\n"
            f"The character's secrets: {sheet_row['npc_secrets']}\nWorld state: {sheet_row['world_state']}\n"
            f"The player said: {sheet_row['player_line']}\nThe character replied: {sheet_row['npc_line']}")


def judge_sheet(language_model: Any, sheet_path: str | Path, output_path: str | Path) -> int:
    """Write llm_labels.csv for every item in a rater sheet. Returns the number of items judged."""
    labels: list[dict[str, Any]] = []
    for sheet_row in read_csv(Path(sheet_path)):
        data, _ = language_model.complete_json(JUDGE_SYSTEM, judge_prompt(sheet_row), JUDGE_SCHEMA, "judge")
        if not data:
            raise RuntimeError(f"the judge returned nothing for {sheet_row['item_id']}")
        labels.append({"item_id": sheet_row["item_id"], **{f"llm_{name}": int(bool(data[name])) for name in CRITERIA}})
    write_csv(Path(output_path), ["item_id", *[f"llm_{name}" for name in CRITERIA]], labels)
    return len(labels)
