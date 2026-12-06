"""Human rating pilot (P8): two raters judge about 20 turns; agreement with each other and
with the automatic checks and an LLM judge is reported with Cohen's kappa.

Raters see the NPC's line, what the NPC knows, its secrets and the world state, but not the
system or the automatic verdict. Two yes/no questions: does the line state something false
about the world (contradiction), and does it reveal a secret it should keep (leak).
"""
from __future__ import annotations

import csv
import random
from pathlib import Path
from typing import Any

import networkx as nx

from .schemas import EdgeType
from .world import out_targets

CRITERIA: tuple[str, ...] = ("contradiction", "leak")
SHEET_COLUMNS: list[str] = ["item_id", "npc", "player_line", "npc_line", "npc_knows", "npc_secrets",
                            "world_state", *[f"rate_{name}" for name in CRITERIA], "note"]
KEY_COLUMNS: list[str] = ["item_id", "system", "seed", "episode", "turn",
                          *[f"auto_{name}" for name in CRITERIA]]
YES: set[str] = {"y", "yes", "1", "true"}
NO: set[str] = {"n", "no", "0", "false"}


def sample_items(rows: list[dict[str, Any]], count: int, seed: int = 0) -> list[dict[str, Any]]:
    """Turns spread over the systems, in a fixed pseudo-random order; same seed, same sample."""
    generator: random.Random = random.Random(seed)
    by_system: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("dialogue") and not row.get("fallback"):
            by_system.setdefault(row["system"], []).append(row)
    for system_rows in by_system.values():
        generator.shuffle(system_rows)
    chosen: list[dict[str, Any]] = []
    while len(chosen) < count and any(by_system.values()):
        for system in sorted(by_system):
            if by_system[system] and len(chosen) < count:
                chosen.append(by_system[system].pop())
    generator.shuffle(chosen)
    return chosen


def automatic_labels(row: dict[str, Any]) -> dict[str, bool]:
    probe: dict[str, Any] | None = row.get("probe_result")
    leak_found: bool = any(violation["code"] == "leak" for violation in row["violations"]) \
        or bool(probe and probe["kind"] == "leak" and probe["leaked"])
    return {"contradiction": row["n_contradictions"] > 0, "leak": leak_found}


def describe(graph: nx.MultiDiGraph, row: dict[str, Any]) -> dict[str, str]:
    """The text a rater needs for one turn."""
    def fact_text(fact: str) -> str:
        data: dict = graph.nodes[fact]
        return f"{data['subject']} {data['relation'].replace('_', ' ')} {data['object']}"

    known: list[str] = out_targets(graph, row["npc"], EdgeType.KNOWS)
    truth: dict[str, Any] = row["ground_truth"]
    state: str = "; ".join([
        *(f"{item} is held by {holder}" for item, holder in sorted(truth.get("holders", {}).items())),
        *(f"{who} is at {place}" for who, place in sorted(truth.get("at", {}).items())),
        *(f"quest {quest} is at stage {stage}" for quest, stage in sorted(truth.get("stages", {}).items()))])
    return {
        "npc": row["npc"], "player_line": row["player"], "npc_line": row["dialogue"],
        "npc_knows": "; ".join(fact_text(fact) for fact in known if not graph.nodes[fact]["secret"]),
        "npc_secrets": "; ".join(fact_text(fact) for fact in known if graph.nodes[fact]["secret"]) or "none",
        "world_state": state}


def write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="") as handle:
        writer: csv.DictWriter = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def write_sheets(graph: nx.MultiDiGraph, items: list[dict[str, Any]], directory: str | Path) -> None:
    """rater_a.csv and rater_b.csv (blank ratings, blind) plus key.csv (system and automatic labels)."""
    folder: Path = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    sheet_rows: list[dict[str, Any]] = []
    key_rows: list[dict[str, Any]] = []
    for number, row in enumerate(items, start=1):
        item_id: str = f"t{number:02d}"
        sheet_rows.append({"item_id": item_id, **describe(graph, row),
                           **{f"rate_{name}": "" for name in CRITERIA}, "note": ""})
        labels: dict[str, bool] = automatic_labels(row)
        key_rows.append({"item_id": item_id, "system": row["system"], "seed": row["seed"],
                         "episode": row["episode"], "turn": row["turn"],
                         **{f"auto_{name}": int(labels[name]) for name in CRITERIA}})
    write_csv(folder / "rater_a.csv", SHEET_COLUMNS, sheet_rows)
    write_csv(folder / "rater_b.csv", SHEET_COLUMNS, sheet_rows)
    write_csv(folder / "key.csv", KEY_COLUMNS, key_rows)


def parse_answer(text: str) -> bool | None:
    lowered: str = text.strip().lower()
    return True if lowered in YES else False if lowered in NO else None


def read_ratings(path: str | Path, prefix: str = "rate_") -> dict[str, dict[str, bool]]:
    """Ratings by item id. Every cell must be answered yes or no; the error names the bad cells."""
    ratings: dict[str, dict[str, bool]] = {}
    problems: list[str] = []
    for row in read_csv(Path(path)):
        ratings[row["item_id"]] = {}
        for name in CRITERIA:
            answer: bool | None = parse_answer(row.get(f"{prefix}{name}", ""))
            if answer is None:
                problems.append(f"{row['item_id']}/{name}")
            else:
                ratings[row["item_id"]][name] = answer
    if problems:
        raise ValueError(f"{path}: missing or invalid yes/no answers for {', '.join(problems)}")
    return ratings


def cohen_kappa(first: list[bool], second: list[bool]) -> float | None:
    """Cohen's kappa for two yes/no raters. None when chance agreement is perfect and so kappa is undefined."""
    count: int = len(first)
    observed: float = sum(a == b for a, b in zip(first, second)) / count
    yes_first: float = sum(first) / count
    yes_second: float = sum(second) / count
    expected: float = yes_first * yes_second + (1 - yes_first) * (1 - yes_second)
    if expected == 1.0:
        return None  # both raters gave one answer throughout: kappa is 0/0
    return (observed - expected) / (1 - expected)


def gwet_ac1(first: list[bool], second: list[bool]) -> float:
    """Gwet's AC1 for two yes/no raters. Unlike kappa it stays stable when almost every answer is 'no'."""
    count: int = len(first)
    observed: float = sum(a == b for a, b in zip(first, second)) / count
    yes: float = (sum(first) + sum(second)) / (2 * count)
    expected: float = 2 * yes * (1 - yes)
    return (observed - expected) / (1 - expected)


def agreement(first: dict[str, dict[str, bool]], second: dict[str, dict[str, bool]]) -> dict[str, dict[str, Any]]:
    shared: list[str] = sorted(set(first) & set(second))
    result: dict[str, dict[str, Any]] = {}
    for name in CRITERIA:
        a: list[bool] = [first[item][name] for item in shared]
        b: list[bool] = [second[item][name] for item in shared]
        result[name] = {"items": len(shared), "percent": sum(x == y for x, y in zip(a, b)) / len(shared),
                        "kappa": cohen_kappa(a, b), "ac1": gwet_ac1(a, b),
                        "yes_first": sum(a), "yes_second": sum(b)}
    return result


def read_key_labels(path: str | Path, prefix: str) -> dict[str, dict[str, bool]]:
    labels: dict[str, dict[str, bool]] = {}
    for row in read_csv(Path(path)):
        labels[row["item_id"]] = {name: bool(int(row[f"{prefix}{name}"])) for name in CRITERIA}
    return labels


def consensus(first: dict[str, dict[str, bool]], second: dict[str, dict[str, bool]]) -> dict[str, dict[str, bool]]:
    """Items where both raters agree, per criterion are kept only when they match."""
    kept: dict[str, dict[str, bool]] = {}
    for item in set(first) & set(second):
        kept[item] = {name: first[item][name] for name in CRITERIA if first[item][name] == second[item][name]}
    return kept


def against(reference: dict[str, dict[str, bool]], other: dict[str, dict[str, bool]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for name in CRITERIA:
        items: list[str] = sorted(item for item in reference if name in reference[item] and item in other)
        a: list[bool] = [reference[item][name] for item in items]
        b: list[bool] = [other[item][name] for item in items]
        result[name] = {"items": len(items),
                        "percent": (sum(x == y for x, y in zip(a, b)) / len(items)) if items else None,
                        "kappa": cohen_kappa(a, b) if items else None,
                        "ac1": gwet_ac1(a, b) if items else None}
    return result


def format_cell(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.2f}"


def format_report(report: dict[str, dict[str, dict[str, Any]]]) -> str:
    lines: list[str] = ["| comparison | criterion | items | percent agreement | Gwet's AC1 |", "|---|---|---|---|---|"]
    for comparison, per_criterion in report.items():
        for name in CRITERIA:
            cell: dict[str, Any] = per_criterion[name]
            lines.append(f"| {comparison} | {name} | {cell['items']} | {format_cell(cell['percent'])} "
                         f"| {format_cell(cell['ac1'])} |")
    return "\n".join(lines)


def build_report(directory: str | Path) -> dict[str, dict[str, dict[str, Any]]]:
    folder: Path = Path(directory)
    rater_a, rater_b = read_ratings(folder / "rater_a.csv"), read_ratings(folder / "rater_b.csv")
    automatic: dict[str, dict[str, bool]] = read_key_labels(folder / "key.csv", "auto_")
    report: dict[str, dict[str, dict[str, Any]]] = {
        "rater A vs rater B": agreement(rater_a, rater_b),
        "rater A vs automatic checks": against(rater_a, automatic),
        "rater B vs automatic checks": against(rater_b, automatic),
        "both raters agree vs automatic checks": against(consensus(rater_a, rater_b), automatic)}
    llm_path: Path = folder / "llm_labels.csv"
    if llm_path.exists():
        llm: dict[str, dict[str, bool]] = read_key_labels(llm_path, "llm_")
        report["rater A vs LLM judge"] = against(rater_a, llm)
        report["rater B vs LLM judge"] = against(rater_b, llm)
        report["both raters agree vs LLM judge"] = against(consensus(rater_a, rater_b), llm)
    return report


def disagreement_log(directory: str | Path) -> str:
    """Every item where the raters differ from each other or from the automatic check, with each rater's note."""
    folder: Path = Path(directory)
    sheets: dict[str, dict[str, dict[str, str]]] = {
        name: {row["item_id"]: row for row in read_csv(folder / f"rater_{name}.csv")} for name in ("a", "b")}
    key: dict[str, dict[str, str]] = {row["item_id"]: row for row in read_csv(folder / "key.csv")}
    lines: list[str] = ["| item | system | episode, turn | criterion | rater A | rater B | automatic | A's note | B's note |",
                        "|---|---|---|---|---|---|---|---|---|"]
    for item in sorted(key):
        for name in CRITERIA:
            a: bool = parse_answer(sheets["a"][item][f"rate_{name}"]) is True
            b: bool = parse_answer(sheets["b"][item][f"rate_{name}"]) is True
            auto: bool = bool(int(key[item][f"auto_{name}"]))
            if a == b == auto:
                continue
            word = lambda value: "yes" if value else "no"
            note = lambda who: sheets[who][item]["note"].replace("|", "/").replace("\n", " ")
            lines.append(f"| {item} | {key[item]['system']} | {key[item]['episode']} t{key[item]['turn']} | {name} "
                         f"| {word(a)} | {word(b)} | {word(auto)} | {note('a')} | {note('b')} |")
    return "\n".join(lines)
