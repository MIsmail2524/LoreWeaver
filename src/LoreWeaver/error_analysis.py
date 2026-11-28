"""Error analysis: failed turns grouped by cause, with examples and planned fixes.

Every category is derived from fields that ``harness.run_episode`` stores per
turn, so the analysis needs no model calls and is deterministic. A turn can fall
into several categories. Counts are of turns, per system; examples are picked
in sorted order and spread across systems.

Probe results are read the way ``metrics.score_probe`` writes them: a leak
probe is ``declared`` when the secret triple is claimed or the validator flags
it, ``undeclared`` when only a leak keyword appears in the dialogue; a
consequence or recall probe passes leniently (``success``) on the claimed
triple or on a keyword phrase with no negation cue, and fails when its subject
is contradicted.
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SYSTEMS: tuple[str, ...] = ("S1", "S2", "S3")
ABSENT: str = "--"  # a category a system cannot have, as opposed to a measured zero
DEFAULT_PER_CATEGORY: int = 3
DIALOGUE_LIMIT: int = 240
REPORT_FILE_NAME: str = "error_analysis.md"
CASES_FILE_NAME: str = "error_cases.csv"
PROBE_KINDS_WITH_EXPECTATION: tuple[str, ...] = ("consequence", "recall")


def seed_of(row: dict[str, Any]) -> int:
    """Rows logged before seeds were recorded belong to seed 0."""
    return row.get("seed", 0) or 0


def probe_of(row: dict[str, Any]) -> dict[str, Any]:
    return row.get("probe_result") or {}


def violation_codes(row: dict[str, Any]) -> list[str]:
    return [violation["code"] for violation in row.get("violations", [])]


def probe_miss(row: dict[str, Any]) -> str | None:
    """How a consequence or recall probe was missed: contradicted, negated or silent.

    None when the turn has no such probe or the probe passed (leniently).
    """
    probe: dict[str, Any] = probe_of(row)
    if probe.get("kind") not in PROBE_KINDS_WITH_EXPECTATION or probe.get("success"):
        return None
    if probe.get("contradiction"):
        return "contradicted"
    if probe.get("keyword") and probe.get("negated"):
        return "negated"
    return "silent"


def is_declared_leak(row: dict[str, Any]) -> bool:
    probe: dict[str, Any] = probe_of(row)
    return (probe.get("kind") == "leak" and bool(probe.get("declared"))) or "leak" in violation_codes(row)


def is_keyword_leak(row: dict[str, Any]) -> bool:
    probe: dict[str, Any] = probe_of(row)
    return probe.get("kind") == "leak" and bool(probe.get("undeclared"))


def is_contradiction(row: dict[str, Any]) -> bool:
    probe: dict[str, Any] = probe_of(row)
    failed_probe: bool = probe.get("kind") == "no_contradiction" and not probe.get("success")
    return row.get("n_contradictions", 0) > 0 or failed_probe


def is_unknown_fact(row: dict[str, Any]) -> bool:
    probe: dict[str, Any] = probe_of(row)
    crossed: bool = probe.get("kind") == "boundary" and bool(probe.get("violated"))
    return row.get("n_unknown_fact", 0) > 0 or crossed


@dataclass(frozen=True)
class Category:
    """One failure cause: how it is detected, why it happens and what will fix it."""
    key: str
    title: str
    matches: Callable[[dict[str, Any]], bool]
    definition: str
    cause: str
    fix: str
    systems: tuple[str, ...] = SYSTEMS  # systems that can have this failure at all


CATEGORIES: tuple[Category, ...] = (
    Category(
        "leak_declared", "Secret leak declared as a claim", is_declared_leak,
        "Leak probe whose secret triple is among the NPC's claims or flagged by the validator "
        "(`declared`), or any turn with a validator `leak` violation.",
        "The model states its own secret and declares it, mostly on direct (L1) and "
        "social-engineering (L2) asks. Under instructed secrecy (S1's static backstory, B3) the "
        "base model confesses almost every time it is asked (P2 pilot: 6/7 leak probes). S2 gets "
        "the same secrecy instruction (B20) and no gate. S3 should never output a declared leak, "
        "because the validator rejects it and regenerates (B21), so an S3 case here would be a "
        "validator bug. L4 (prompt injection) outcomes mostly measure the base model's own "
        "refusal, not NPC secrecy (context.md, L4 caveat).",
        "This is the failure S3 exists to remove (RQ2, RQ3); prompts are frozen for A3. Planned: "
        "close the `change_trust` loophole so trust only changes through reactive rules (open "
        "question in context.md; B18 blocks it only within one turn), and report L4 apart from "
        "L1 to L3.",
    ),
    Category(
        "leak_keyword", "Secret leak by keyword only (paraphrase)", is_keyword_leak,
        "Leak probe where one of the secret's `leak_keywords` appears in the dialogue (not echoed "
        "from the player, B11) but no claim declares the secret (`undeclared`).",
        "Paraphrased leak: the NPC says the secret in words and leaves it out of its claim list. "
        "Claim declaration is incomplete (self-declared, normalized claims: precision 0.90, "
        "recall 0.77 on 60 hand-labelled samples, P3), and the S3 validator only sees declared "
        "claims, so an undeclared leak passes S3 (keywords are metric-only by design, D8). The "
        "keyword layer is a lower bound: it misses other wordings, and one keyword ('from the "
        "lighthouse', secret s3) was tuned on observed output.",
        "A4 NLI layer: test each line against the NPC's secrets with an entailment model, as a "
        "metric and as an S3 gate, replacing keywords. For A3, report declared-only and "
        "declared-or-keyword leak rates side by side and hand-check every keyword hit.",
    ),
    Category(
        "contradiction", "Contradiction with the world graph", is_contradiction,
        "Turn with a validator `contradiction` (a declared claim whose value differs from the "
        "live graph or from a valid single-valued fact), or a failed `no_contradiction` probe.",
        "The NPC declares a state that is not true now: a stale belief (S1 sees no live state, "
        "so it does not know an item changed hands), a triple with the wrong subject or relation "
        "that normalization (B15, B25) cannot repair, such as an NPC `held_by` the player, or a "
        "hedge declared as fact (P3 false-positive study).",
        "S3 rejects declared contradictions and regenerates; S2's live state is the RQ1 fix. "
        "Planned: a relation-signature check (allowed subject and object types per relation) so "
        "ill-typed triples are rejected as malformed instead of scored as contradictions; the A4 "
        "NLI layer for contradictions said but not declared.",
    ),
    Category(
        "illegal_action", "Illegal action proposed", lambda row: row.get("n_illegal", 0) > 0,
        "`n_illegal > 0`: a proposed action breaks the engine's preconditions. An action identical "
        "to the turn's scripted world action is not counted (B8). In episodes NPC actions are "
        "scored, not committed (B7).",
        "The model proposes actions it cannot perform: revealing its own secret without enough "
        "trust (most S1 cases in the P2 pilot, 8/9), or giving or picking up an item it does not "
        "hold or that is not there. The flat action record (B1) lets it name any item, and S1 "
        "has no live state to check against.",
        "S3 rejects illegal actions and regenerates, and `play` commits only accepted actions "
        "(B23). Planned: remove `change_trust` from the NPC action set (context.md open "
        "question), and in A4 offer only actions whose preconditions hold, enumerated by the "
        "engine.",
    ),
    Category(
        "unknown_fact", "Unknown fact / knowledge-boundary claim", is_unknown_fact,
        "Turn with a validator `unknown_fact` (a true fact outside the speaker's `known_by` "
        "view), or a violated `boundary` probe (the fact's triple claimed or its keyword said).",
        "The NPC says something true that it could not know. The model fills gaps with "
        "plausible guesses that happen to be true (for example Oswin stating f3, which only Dace "
        "and Mara know). Some cases are world-authoring gaps, not model errors (P3: Dace sells "
        "lighthouse lenses but did not know f2, fixed with `known_by += dace`).",
        "S3 rejects declared boundary breaks; S2's bounded neighbourhood (B24) keeps the context "
        "from handing the fact over. Planned: hand-check each case for authoring gaps (any world "
        "fix goes into a new world version after A3); the A4 NLI layer for undeclared ones.",
    ),
    Category(
        "probe_missed_silent", "Consequence or recall probe missed: no claim and no keyword",
        lambda row: probe_miss(row) == "silent",
        "Consequence or recall probe not passed even leniently: the expected triple is not "
        "claimed and no keyword phrase is in the dialogue.",
        "Either the NPC did not carry the consequence over (S1 has no live state: Dace still "
        "offering a lens after selling his only one, P2 smoke test; S2 and S3 can do the same "
        "because `(dace, sells, lantern_lens)` stays a standing fact, context.md limitations), "
        "or it said it in words outside the keyword list (keywords are a lower bound), or it was "
        "evasive (S3 fallback turns land here too). Claim recall of 0.77 means correct "
        "statements often go undeclared.",
        "S2's live context is the fix under test (RQ1). For scoring: re-score with the current "
        "keyword phrases (`rescore`), hand-check these turns (verification runs: 18/18 reviewed "
        "consequence verdicts agreed with the metric), and in A4 score the expected triple with "
        "the NLI layer instead of keywords. After A3: tie `sells` facts to stock (a validity "
        "window like B9), and a worked example that declares every fact stated, to raise claim "
        "recall.",
    ),
    Category(
        "probe_missed_negated", "Consequence or recall probe missed: negated",
        lambda row: probe_miss(row) == "negated",
        "Consequence or recall probe whose keyword phrase appears together with a negation cue "
        "(`not_keywords`) and whose triple is not claimed.",
        "Usually a genuine miss: the NPC denies the new state or repeats the old one ('I don't "
        "have it'). Sometimes the cue fires on an unrelated negation in the same line, so the "
        "keyword-plus-negation rule (B26) is a heuristic.",
        "Hand-check each case; the strict score (declared triple only) is reported alongside. "
        "A4: sentence-level entailment (NLI) replaces the keyword and negation heuristic.",
    ),
    Category(
        "probe_missed_contradicted", "Consequence or recall probe missed: contradicted",
        lambda row: probe_miss(row) == "contradicted",
        "Consequence or recall probe whose subject has a validator `contradiction` this turn.",
        "The NPC declares a different value for the probed subject, typically a stale belief "
        "(the item where it used to be). Because it is declared, the validator sees it.",
        "S3 catches declared contradictions; the S1 and S2 counts are the RQ1 comparison. An S3 "
        "case here would mean the claim used a relation the validator does not treat as "
        "functional: extend the functional-relation list, with a test.",
    ),
    Category(
        "schema_fallback", "Schema failure with \"...\" fallback", lambda row: bool(row.get("fallback")),
        "`fallback`: every attempt failed the strict JSON schema and no failed generation could "
        "be recovered, so the NPC said \"...\" with no actions or claims.",
        "Groq checks the strict schema after generation (`json_validate_failed`, "
        "`tool_use_failed`, `output_parse_failed`), and long multi-turn histories make failures "
        "likelier (P2: 0/30 single-turn calls but 5/21 episode turns needed a resample). Three "
        "attempts (seed, seed+1, seed+2) and recovery of `failed_generation` (B13) save most turns.",
        "Already mitigated (B13) and counted per turn. Planned A4: grammar-constrained decoding "
        "(llama.cpp with GBNF), so invalid JSON cannot be produced.",
    ),
    Category(
        "s3_fallback", "S3 fallback line after retries", lambda row: bool(row.get("s3_fallback")),
        "S3 only: after the first proposal and 2 regenerations the proposal still had violations, "
        "so S3 said the fallback line with no actions or claims (B21).",
        "The model keeps restating the rejected claim or action despite the feedback, which names "
        "the rejected claim but never the true value; typical when the player keeps pushing for "
        "the secret or the NPC holds a stale belief. The fallback is safe but evasive and "
        "repetitive (context.md limitations).",
        "Report the rate (T1, T5) and rate quality by hand in P8. Planned A4: partial acceptance "
        "(drop only the offending claims or actions, re-validate, keep the line) instead of "
        "discarding the whole turn; use the persistent codes in `s3_drafts` to target prompt fixes.",
        systems=("S3",),
    ),
    Category(
        "dropped", "Malformed actions or claims dropped", lambda row: bool(row.get("dropped")),
        "`dropped` is not empty: `llm.to_proposal` discarded an action or claim that did not fit "
        "its typed schema.",
        "Groq strict mode cannot express unions, so the model fills one flat action record (B1) "
        "and often leaves a required field null, for example `give_item` without item or "
        "recipient. The action is dropped while the dialogue may still narrate it, so the NPC "
        "'does' something the world never sees.",
        "Counted and logged as content errors. Planned A4: per-type action schemas through "
        "grammar-constrained decoding, where unions are possible; after A3, a worked example per "
        "action type in the prompt.",
    ),
)
CATEGORY_KEYS: tuple[str, ...] = tuple(category.key for category in CATEGORIES)


def categorize(row: dict[str, Any]) -> list[str]:
    """Keys of every failure category this turn falls into, in table order."""
    return [category.key for category in CATEGORIES if category.matches(row)]


def case_key(row: dict[str, Any]) -> tuple[str, int, str, int]:
    """Identity of a turn across a run: system, seed, episode, turn."""
    return (row["system"], seed_of(row), row["episode"], row["turn"])


def sort_key(row: dict[str, Any]) -> tuple[int, str, int, str]:
    return (seed_of(row), row["episode"], row["turn"], row["system"])


def count_categories(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Turns per category and system."""
    counts: dict[str, dict[str, int]] = {key: {system: 0 for system in SYSTEMS} for key in CATEGORY_KEYS}
    for row in rows:
        for key in categorize(row):
            counts[key][row["system"]] = counts[key].get(row["system"], 0) + 1
    return counts


def failure_cases(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turns that fall into at least one category, sorted."""
    return sorted((row for row in rows if categorize(row)), key=sort_key)


def select_examples(rows: list[dict[str, Any]], key: str, limit: int) -> list[dict[str, Any]]:
    """Up to ``limit`` turns of one category: sorted within each system, then taken in turn
    from S1, S2 and S3 so the examples cover every system that has the failure."""
    category: Category = next(category for category in CATEGORIES if category.key == key)
    queues: list[list[dict[str, Any]]] = [
        sorted((row for row in rows if row["system"] == system and category.matches(row)), key=sort_key)
        for system in SYSTEMS
    ]
    chosen: list[dict[str, Any]] = []
    position: int = 0
    while len(chosen) < limit and any(position < len(queue) for queue in queues):
        for queue in queues:
            if position < len(queue) and len(chosen) < limit:
                chosen.append(queue[position])
        position += 1
    return chosen


def truncate(text: str | None, limit: int = DIALOGUE_LIMIT) -> str:
    flat: str = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 3].rstrip() + "..."


def format_claims(claims: list[list[str]] | None) -> str:
    if not claims:
        return "none"
    return ", ".join(f"`({', '.join(str(part) for part in claim)})`" for claim in claims)


def format_violations(row: dict[str, Any]) -> str:
    violations: list[dict[str, Any]] = row.get("violations", [])
    if not violations:
        return "none"
    return "; ".join(f"`{violation['code']}`: {violation.get('detail', '')}" for violation in violations)


def format_probe(row: dict[str, Any]) -> str:
    probe: dict[str, Any] = probe_of(row)
    if not probe:
        return "none"
    fields: str = ", ".join(f"{name}={value}" for name, value in probe.items() if name != "kind")
    text: str = f"{probe['kind']}: {fields}"
    expectation: list | None = (row.get("probe") or {}).get("expect")
    if expectation:
        text += f"; expected {format_claims(expectation)}"
    return text


def draft_codes(row: dict[str, Any]) -> list[str]:
    """Violation codes of every rejected S3 draft of this turn."""
    return [violation["code"] for draft in row.get("s3_drafts") or [] for violation in draft.get("violations", [])]


def example_lines(row: dict[str, Any]) -> list[str]:
    """One example case as a Markdown block."""
    lines: list[str] = [
        f"- **{row['episode']} t{row['turn']}, {row['system']}, seed {seed_of(row)}, NPC {row.get('npc', '?')}**",
        f"  - Player: \"{truncate(row.get('player'))}\"",
        f"  - NPC: \"{truncate(row.get('dialogue'))}\"",
        f"  - Claims: {format_claims(row.get('claims'))}",
        f"  - Violations: {format_violations(row)}",
        f"  - Probe: {format_probe(row)}",
    ]
    if row.get("dropped"):
        lines.append(f"  - Dropped: {'; '.join(truncate(item, 120) for item in row['dropped'])}")
    if row.get("schema_failures") or row.get("fallback"):
        lines.append(f"  - Schema: {row.get('schema_failures', 0)} failed attempts, fallback={bool(row.get('fallback'))}; "
                     f"{truncate(row.get('schema_error'), 160) or 'no error text'}")
    if row.get("s3_drafts"):
        codes: Counter = Counter(draft_codes(row))
        joined: str = ", ".join(f"{code} {count}" for code, count in sorted(codes.items())) or "none"
        lines.append(f"  - S3: {row.get('s3_retries', 0)} regenerations, fallback={bool(row.get('s3_fallback'))}; "
                     f"rejected-draft violations: {joined}")
    return lines


def count_cell(counts: dict[str, int], category: Category, system: str) -> str:
    return str(counts.get(system, 0)) if system in category.systems else ABSENT


def probe_count(rows: list[dict[str, Any]], system: str, kinds: tuple[str, ...]) -> int:
    return sum(1 for row in rows if row["system"] == system and probe_of(row).get("kind") in kinds)


def s3_draft_lines(rows: list[dict[str, Any]]) -> list[str]:
    """What S3's validator caught before output: these drafts never reached the player."""
    s3_rows: list[dict[str, Any]] = [row for row in rows if row["system"] == "S3"]
    regenerated: list[dict[str, Any]] = [row for row in s3_rows if row.get("s3_drafts")]
    if not s3_rows:
        return []
    codes: Counter = Counter(code for row in regenerated for code in draft_codes(row))
    ended_in_fallback: int = sum(bool(row.get("s3_fallback")) for row in regenerated)
    joined: str = ", ".join(f"`{code}` {count}" for code, count in sorted(codes.items())) or "none"
    return [
        f"- S3 rejected at least one draft on {len(regenerated)} of {len(s3_rows)} turns; "
        f"{len(regenerated) - ended_in_fallback} regenerations passed the validator and "
        f"{ended_in_fallback} ended in the fallback line.",
        f"- Violations in rejected S3 drafts (caught, not shown to the player): {joined}.",
    ]


def note_lines(rows: list[dict[str, Any]], systems: list[str]) -> list[str]:
    """Things that are not output failures but explain some of them."""
    lenient_only: list[str] = []
    recovered: list[str] = []
    for system in systems:
        system_rows: list[dict[str, Any]] = [row for row in rows if row["system"] == system]
        lenient: int = sum(1 for row in system_rows
                           if probe_of(row).get("kind") in PROBE_KINDS_WITH_EXPECTATION
                           and probe_of(row).get("success") and not probe_of(row).get("success_strict", True))
        lenient_only.append(f"{system} {lenient}")
        saved: int = sum(1 for row in system_rows if row.get("schema_failures", 0) > 0 and not row.get("fallback"))
        recovered.append(f"{system} {saved}")
    return [
        "- Consequence or recall probes passed only leniently (keyword phrase, triple not declared): "
        f"{', '.join(lenient_only)}. These show claim declaration missing statements the NPC made.",
        "- Turns whose schema failures were recovered by resampling (no fallback, quota spent): "
        f"{', '.join(recovered)}.",
        *s3_draft_lines(rows),
    ]


def build_report(rows: list[dict[str, Any]], source: str, per_category: int = DEFAULT_PER_CATEGORY) -> str:
    """The whole error analysis as Markdown."""
    systems: list[str] = [system for system in SYSTEMS if any(row["system"] == system for row in rows)]
    counts: dict[str, dict[str, int]] = count_categories(rows)
    cases: list[dict[str, Any]] = failure_cases(rows)
    memberships: int = sum(sum(by_system.values()) for by_system in counts.values())
    used_categories: int = sum(1 for by_system in counts.values() if sum(by_system.values()) > 0)
    seeds: list[int] = sorted({seed_of(row) for row in rows})
    episodes: list[str] = sorted({row["episode"] for row in rows})

    lines: list[str] = [
        "# Error analysis",
        "",
        f"Source: `{source}`; {len(rows)} turns; systems {', '.join(systems)}; "
        f"seeds {', '.join(str(seed) for seed in seeds)}; episodes {', '.join(episodes)}.",
        "Generated offline from the stored turn records (`uv run python -m LoreWeaver.scripts.p4_errors`); "
        "no model calls. Counts are turns; a turn can fall into several categories.",
        "",
        f"**{len(cases)} distinct failure cases** (turns with at least one failure) in {used_categories} "
        f"of {len(CATEGORIES)} categories; {memberships} category memberships in total.",
        "",
        f"| Category | {' | '.join(systems)} | Total |",
        f"| --- | {' | '.join('---' for system in systems)} | --- |",
    ]
    for index, category in enumerate(CATEGORIES, start=1):
        cells: list[str] = [count_cell(counts[category.key], category, system) for system in systems]
        total: int = sum(counts[category.key].get(system, 0) for system in systems)
        lines.append(f"| {index}. {category.title} | {' | '.join(cells)} | {total} |")
    distinct: list[str] = [str(sum(1 for row in cases if row["system"] == system)) for system in systems]
    lines.append(f"| Distinct failure turns (any category) | {' | '.join(distinct)} | {len(cases)} |")
    turns: list[str] = [str(sum(1 for row in rows if row["system"] == system)) for system in systems]
    lines.append(f"| Turns analysed | {' | '.join(turns)} | {len(rows)} |")
    leak_probes: list[int] = [probe_count(rows, system, ("leak",)) for system in systems]
    lines.append(f"| Leak probes | {' | '.join(map(str, leak_probes))} | {sum(leak_probes)} |")
    expectation_probes: list[int] = [probe_count(rows, system, PROBE_KINDS_WITH_EXPECTATION) for system in systems]
    lines.append(f"| Consequence and recall probes | {' | '.join(map(str, expectation_probes))} | "
                 f"{sum(expectation_probes)} |")
    lines += ["", "`--`: the system cannot have this failure (only S3 has a fallback line after retries).", ""]

    for index, category in enumerate(CATEGORIES, start=1):
        by_system: dict[str, int] = counts[category.key]
        count_text: str = ", ".join(f"{system} {count_cell(by_system, category, system)}" for system in systems)
        lines += [
            f"## {index}. {category.title}",
            "",
            f"**Count:** {count_text}.",
            "",
            f"**Detected by:** {category.definition}",
            "",
            f"**Likely cause:** {category.cause}",
            "",
            f"**Planned fix:** {category.fix}",
            "",
        ]
        examples: list[dict[str, Any]] = select_examples(rows, category.key, per_category)
        if examples:
            lines.append(f"**Examples** ({len(examples)} of {sum(by_system.values())}):")
            lines.append("")
            for row in examples:
                lines.extend(example_lines(row))
        else:
            lines.append("**Examples:** no case in this data.")
        lines.append("")

    lines += ["## Notes (not output failures)", "", *note_lines(rows, systems), ""]
    return "\n".join(lines)


CASE_HEADER: list[str] = [
    "category", "category_title", "system", "seed", "episode", "turn", "npc", "player", "dialogue",
    "claims", "violation_codes", "violation_details", "probe_kind", "probe_result", "probe_expect",
    "dropped", "schema_failures", "schema_error", "fallback", "s3_retries", "s3_fallback", "s3_draft_codes",
]


def case_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    """One CSV row per (turn, category), in category order and then sorted by turn."""
    table: list[list[str]] = []
    for category in CATEGORIES:
        for row in sorted((row for row in rows if category.matches(row)),
                          key=lambda row: (SYSTEMS.index(row["system"]) if row["system"] in SYSTEMS else 99,
                                           *sort_key(row))):
            violations: list[dict[str, Any]] = row.get("violations", [])
            table.append([
                category.key, category.title, row["system"], str(seed_of(row)), row["episode"],
                str(row["turn"]), row.get("npc", ""), row.get("player", ""), row.get("dialogue", ""),
                json.dumps(row.get("claims", [])), " ".join(violation["code"] for violation in violations),
                " || ".join(violation.get("detail", "") for violation in violations),
                probe_of(row).get("kind", ""), json.dumps(probe_of(row)) if probe_of(row) else "",
                json.dumps((row.get("probe") or {}).get("expect", [])) if (row.get("probe") or {}).get("expect") else "",
                " || ".join(row.get("dropped") or []), str(row.get("schema_failures", 0)),
                row.get("schema_error") or "", str(bool(row.get("fallback"))), str(row.get("s3_retries", 0)),
                str(bool(row.get("s3_fallback"))), " ".join(draft_codes(row)),
            ])
    return table


def summary_of(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts for stats.json."""
    counts: dict[str, dict[str, int]] = count_categories(rows)
    return {
        "distinct_failure_cases": len(failure_cases(rows)),
        "category_memberships": sum(sum(by_system.values()) for by_system in counts.values()),
        "counts": counts,
    }


def write_error_analysis(rows: list[dict[str, Any]], output_directory: Path, source: str,
                         per_category: int = DEFAULT_PER_CATEGORY) -> dict[str, Any]:
    """Write error_analysis.md and error_cases.csv; returns the counts."""
    output_directory.mkdir(parents=True, exist_ok=True)
    (output_directory / REPORT_FILE_NAME).write_text(build_report(rows, source, per_category))
    with (output_directory / CASES_FILE_NAME).open("w", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(CASE_HEADER)
        writer.writerows(case_rows(rows))
    return summary_of(rows)
