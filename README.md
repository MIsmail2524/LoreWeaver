<div align="center">

<img src="assets/brand/logo_horizontal.svg" width="520" alt="LoreWeaver: consistent, secret-keeping NPCs over a symbolic world graph">

**LLM game characters that stay consistent and keep secrets. The model proposes; a deterministic validator over a world graph decides what is true.**

[![Live demo](https://img.shields.io/badge/live%20demo-Railway-0B0D0E?style=flat-square&logo=railway&logoColor=white)](https://loreweaver.up.railway.app/)
[![CI](https://github.com/MIsmail2524/LoreWeaver/actions/workflows/ci.yml/badge.svg)](https://github.com/MIsmail2524/LoreWeaver/actions/workflows/ci.yml)
[![Paper](https://img.shields.io/badge/paper-PDF-B31B1B?style=flat-square)](paper/main.pdf)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)

<img src="paper/figures/graph_panel.png" width="82%" alt="The web UI's live world graph: NPCs, locations, items, quest chain and a trust matrix, redrawn after every turn">

*The engine's state, redrawn after every turn: who is where, who holds what, quest dependencies and a trust matrix.*

</div>

## The problem

Language models make NPCs that talk well and then contradict the world, hand out items they do not have, and leak secrets the moment a player asks politely. LoreWeaver keeps the model out of the world's state. Each turn the model returns a typed **proposal** (dialogue, actions, claim triples). A deterministic validator checks it against a NetworkX property graph and that NPC's knowledge view, and only the engine commits accepted actions, as events in an append-only JSONL log.

```
player turn -> context builder (knowledge view, 2-hop neighbourhood, pinned events)
            -> LLM proposal (structured output)
            -> validator --reject (max 2 retries)--> regenerate / fallback line
            -> engine commit -> event log (replayable)
```

## Results

Three systems on the same 30 scripted episodes (405 turns, 135 per system), with ground truth for every turn:

- **S1** prompt only (persona and chat history)
- **S2** adds graph context (per-NPC knowledge view, 2-hop neighbourhood, pinned events)
- **S3** adds the validator with up to 2 regenerations

| Metric (lower is better unless noted) | S1 | S2 | **S3** |
|---|---|---|---|
| Turns with an illegal action | 9% (12/135) | 9% (12/135) | **0%** (0/135) |
| Turns with a contradiction | 9% (12/135) | 2% (3/135) | **0%** (0/135) |
| Secret leaked | 31% (11/35) | 31% (11/35) | **6%** (2/35) |
| Consequence propagated (higher is better) | 21% (6/28) | 57% (16/28) | 57% (16/28) |
| Tokens per turn | 1,150 | 1,408 | 1,649 |
| End-to-end latency, median / p95 (ms) | 1,097 / 2,202 | 1,195 / 2,549 | 1,161 / 3,367 |

The validator regenerated 15% of S3 turns (20/135) and none ended in the fallback line. Graph context (S2) is what restores forgotten consequences; the validator (S3) is what removes illegal actions and declared-claim leaks.

<div align="center">
<img src="results/a4/figures/f1_paired_differences.png" width="55%" alt="Paired differences between systems with 95% bootstrap intervals over episodes">
</div>

*Difference in rate (first system minus second) with 95% cluster-bootstrap intervals over episodes. For error metrics, negative means the first system is better.*

**Limits, stated plainly.** One seed, one model (`openai/gpt-oss-120b`), and small probe sets (35 leak probes, 28 consequence probes), so the intervals are wide. The validator checks declared claims: a paraphrased leak with no declared claim can pass (2 of 35 leak probes for S3). The NLI safety layer is built and tested but not evaluated. Full tables: `results/a4/tables/`; error analysis: `results/a4/error_analysis.md`.

## Try it

Live demo: **https://loreweaver.up.railway.app/** (hosted model: Gemini 2.5 Flash; falls back to an offline stub model when no key is set). Pick S1, S2 or S3, move, pick up and give items, and talk to the NPCs. "Under the hood" shows each turn's knowledge view, rejected drafts, validator verdicts and committed events. Saved demo games comparing S1, S2 and S3 on the same scripted episodes are loaded at start-up (`docs/demo_script.md`).

```bash
git clone https://github.com/MIsmail2524/LoreWeaver.git && cd LoreWeaver
docker compose up --build        # web UI at http://localhost:8000, offline stub model, no API key
uv sync && uv run pytest -q      # offline tests
./reproduce.sh                   # regenerates the evaluation tables from results/a4/raw, no tokens needed
```

Real model: `GROQ_API_KEY=your-key LW_SERVE_ARGS="" docker compose up --build`, or `GEMINI_API_KEY=...` with `LW_PROVIDER=gemini`.

## What is in the repo

| Path | Contents |
|---|---|
| `src/LoreWeaver/` | Schemas, world loader, engine (the only writer), validator, context builder, LLM client (Groq, Gemini, Ollama), evaluation harness, statistics, web UI |
| `world/`, `episodes/` | The A4 world (4 NPCs, 5 locations, 8 items, 4 quests, 5 secrets) and 30 scripted episodes with per-turn ground truth |
| `results/a4/` | Raw turns, tables, figures, error analysis, memory ablation, cost projection |
| `tests/` | Offline tests for the engine, validator, metrics, harness and LLM client; CI runs lint and tests on every push |
| `saves/` | Recorded demo games for S1, S2 and S3 |
| `assets/` | Logo, NPC portraits, location scenes and icons (SVG with PNG copies) |
| `paper/` | LaTeX source and PDF of the paper |

## Documentation

[Architecture](docs/architecture.md) · [Research overview and protocol](docs/research_overview.md) · [AI card](docs/ai_card.md) · [AI tool declaration](docs/ai_tool_declaration.md) · [Run guide](docs/runbook.md) · [Report](docs/report_skeleton.md) · [Plan](docs/plan.pdf)
