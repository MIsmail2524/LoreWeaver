# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

LoreWeaver: consistent, secret-keeping LLM NPCs over a symbolic world graph. A research project
(course assignments A3 and A4) that compares three NPC systems on scripted multi-turn episodes.

## Commands

Everything runs through uv. There is no `pip`, `venv` or `requirements.txt`.

```bash
uv sync                                   # install locked deps into .venv
uv run pytest -q                          # all tests, offline, no API key needed
uv run pytest tests/test_core.py::test_illegal_give_rejected -q   # one test
uv run pyflakes src tests                 # lint
uv add <pkg> / uv add --dev <pkg>         # change deps (edits pyproject.toml and uv.lock together)
```

Live commands need `GROQ_API_KEY` in `.env` (gitignored; `llm.py` loads it). `LW_MODEL` in `.env` picks the model.
Gemini is an alternative provider: `GEMINI_API_KEY` plus `LW_PROVIDER=gemini` in `.env`, or `--provider gemini`
on `loreweaver` and `groq-check`. One run uses one provider and one model (resume refuses a change).

```bash
uv run groq-check --n 10                                   # key, limits, output reliability
uv run loreweaver play --npc mara --system S3              # interactive
uv run loreweaver run --systems S1 S2 S3 --only e02        # scripted episodes
uv run trace-turn --episode e02 --turn 5 --system S3       # every stage's input/output for one turn
uv run rescore <turns.jsonl> [...]                         # re-score stored turns offline with current validator/metrics
```

P4 (A3) full run, resumable across days: `p4-preflight` → `loreweaver run ... --out runs/a3-main --stop-after-tokens 180000` (then `--resume`) → `p4-qc runs/a3-main` → `p4-stats runs/a3-main/turns.jsonl results/a3`. See README for exact flags.

All scripts in `src/LoreWeaver/scripts/` are uv commands declared in `[project.scripts]` of `pyproject.toml`; add new ones there. Commands use paths relative to the repo root (`world/a3_world.yaml`, `episodes/a3_episodes.yaml`), so run from the root.

## Architecture

Core invariant: **the LLM never writes the world.** Per turn:

```
context builder (context.py) → LLM proposal (llm.py, prompts.py) → validator (validator.py)
  → [S3 only: ≤2 regenerations with feedback, then fallback line] → engine commit (engine.py) → event log (eventlog.py)
```

- `schemas.py`: frozen Pydantic types (nodes, edges, actions, claims, `Proposal`, `Event`). The LLM fills a *flat* action record (Groq strict JSON schema can't do unions); `llm.to_proposal` converts it to typed actions.
- `world.py`: YAML → NetworkX `MultiDiGraph`. Facts carry `known_by`, secrets, `leak_keywords` (metric-only, never shown to the model), and validity windows tied to quest stages.
- `engine.py`: STRIPS-style operators; the **only** writer of the graph. `reactive_rules` derive follow-up events (trust changes, quest unlocks); derived events are logged with `cause` and replayed as-is. `Engine.replay` rebuilds state from the log.
- `context.py`: per-NPC knowledge view, bounded 2-hop neighbourhood (walks only physical/quest edges, never `knows`/`trusts`), pinned recent events.
- `validator.py`: claim normalization (reversed triples, aliases, `holds`→`held_by`, etc.) then action, contradiction, knowledge-boundary and leak checks. Functional relations are checked against live graph state, not the fact table.
- `prompts.py`: S1 = static backstory (instructed secrecy baseline); S2 = live knowledge view; S1 and S2 must be identical except live parts (enforced by a test). `PROMPT_VERSION` / `REGEN_VERSION` are logged in every run.
- `harness.py`: `run_episode` plays scripted episodes. **In episodes, NPC actions are scored, not committed**; the scripted `world` actions are the oracle so ground truth is identical across systems. `run()` adds run units, resume, token guard, manifest (`runplan.py`, `manifest.py`).
- `metrics.py`, `quality.py`, `stats.py`, `analysis.py`: per-turn metrics (illegal action, contradiction, leak levels L1–L4, consequence probes with strict/lenient scoring), run QC, paired cluster bootstrap and exact tests, tables/figures.
- `extract.py`: separate claim extractor, measured in P3 but **not used** in A3.

Systems: S1 prompt-only, S2 graph-RAG + memory, S3 = S2 + validator retry loop.

Tests use `tests/stub_language_model.py` instead of Groq; any new harness/run test should use it.

## Project conventions and constraints

- `context.md` is the running decision/findings log (decisions B1–B27, findings, open questions). Read it before changing scoring, validator or prompt behaviour; add an entry when making a decision. `docs/p4_plan.md` is the current-phase plan; `docs/phase_checklist.md` maps plan subtasks to evidence.
- Changing prompts, validator, leak keywords or episodes changes results. After the `a3-freeze` tag these are frozen for A3; bump `PROMPT_VERSION`/`REGEN_VERSION` on any prompt change. Never mix models across systems or seeds in one run.
- Results in `results/` are kept evidence; re-score rather than overwrite (`rescore` writes `*_rescored.jsonl`). `runs/` is gitignored scratch output.
- Groq free tier: ~200k tokens/day per model, 8k tokens/min. Avoid unnecessary live calls; prefer offline tests and `rescore`.
- Groq strict JSON schema is checked after generation: `llm.py` handles `json_validate_failed`, `tool_use_failed`, 429s and `DailyQuotaExceeded` (run stops cleanly, keeps completed units). Keep that handling intact.
- Scope guard: P5+/A4 items (Elin, gossip, NLI, summaries, embeddings, scaling, Docker) are out of scope for A3 work.
