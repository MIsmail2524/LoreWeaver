# LoreWeaver

Consistent, secret-keeping LLM NPCs over a symbolic world graph.

The LLM never writes the world. Each turn an NPC model returns a typed
**proposal** (dialogue, actions, claim triples). A deterministic validator
checks it against a NetworkX property graph and the NPC's knowledge view; only
the engine commits accepted actions, as events in an append-only JSONL log.

```
player turn → context builder (knowledge view, 2-hop, pinned events)
            → LLM proposal (structured output)
            → validator ──reject (≤2 retries)──► regenerate / fallback line
            → engine commit → event log
```

Research framing, related work and evaluation protocol:
[docs/research_overview.md](docs/research_overview.md). Full team plan:
[docs/plan.pdf](docs/plan.pdf).

## Layout

| Path | Contents |
|------|----------|
| `pyproject.toml`, `uv.lock` | Project metadata, all dependencies (runtime and `dev`), and the exact locked versions |
| `src/LoreWeaver/schemas.py` | Frozen Pydantic schemas: node/edge types, actions, claims, proposal, event |
| `src/LoreWeaver/world.py` | YAML → graph loader and world authoring checks |
| `src/LoreWeaver/engine.py` | STRIPS-style operators; the only writer; replay |
| `src/LoreWeaver/eventlog.py` | Append-only JSONL log; skips a half-written last line |
| `src/LoreWeaver/validator.py` | Action, contradiction and leak checks |
| `src/LoreWeaver/context.py` | Per-NPC knowledge view, 2-hop neighbourhood, pinned events |
| `world/a3_world.yaml` | A3 world: 3 NPCs, 3 quests, 4 locations, 6 items, 10 facts (3 secrets) |
| `src/LoreWeaver/llm.py` | Groq structured-output client: retries, recovery, quota handling, call log |
| `src/LoreWeaver/prompts.py` | S1 (static backstory) and S2 (live knowledge view) prompt templates |
| `src/LoreWeaver/harness.py` | Episode runner: scripted world, ground truth per turn, probes, timing |
| `src/LoreWeaver/metrics.py` | Illegal-action, contradiction, leak (L1–L4), consequence metrics |
| `src/LoreWeaver/cli.py` | `play` (talk to an NPC) and `run` (scripted episodes) |
| `src/LoreWeaver/runplan.py`, `src/LoreWeaver/manifest.py` | Run units, resume bookkeeping, run manifest with checksums |
| `src/LoreWeaver/stats.py`, `src/LoreWeaver/analysis.py` | Paired bootstrap and exact tests; tables and figures from `turns.jsonl` |
| `src/LoreWeaver/quality.py`, `src/LoreWeaver/preflight.py` | Run quality checks and the pre-run go/no-go checks |
| `world/a4_world.yaml`, `episodes/a4_episodes.yaml` | A4 world (Elin, Q4, gossip, 5 secrets) and its 20 new episodes (g01–g20) |
| `docs/p5_plan.md` | Implementation plan for P5: Elin, gossip, Q4, 30 episodes |
| `episodes/a3_episodes.yaml` | 10 scripted episodes (6–10 turns) with ground truth and probes |
| `data/` | Hand-labelled claim-fidelity samples, hand-checked player variants |
| `results/` | Kept run outputs (gate run, history A/B, Groq health check) |
| `src/LoreWeaver/scripts/` | Groq health check, P1 claim fidelity, P2 variants, P3 extraction study, offline re-scoring, `trace_turn.py` (stage-by-stage input/output of one turn) |
| `context.md` | Running log of decisions, findings and status |
| `docs/phase_checklist.md` | Every P1–P3 plan subtask mapped to its evidence |
| `docs/p4_plan.md` | Implementation plan for P4: the A3 run, statistics and report |
| `src/LoreWeaver/webapp.py`, `src/LoreWeaver/web/` | Web game UI: player actions and NPC talk through the engine, SQLite session store |
| `assets/` | Art used by the web UI and the slides: logo, NPC portraits, location scenes (lighthouse dark and lit), item and pipeline icons, slide backgrounds (SVG, with PNG copies in `assets/png/`) |
| `src/LoreWeaver/error_analysis.py`, `src/LoreWeaver/pricing.py` | Failures grouped by cause with planned fixes; list prices for cost per turn |
| `docs/test_sets.md` | Labelled test set per AI component and how it is kept apart from prompt development |
| `docs/proposal/` | A3 proposal (HTML source and PDF) |
| `src/LoreWeaver/extract.py` | Separate claim extractor (measured in P3, not used in A3) |
| `tests/` | Engine, validator, metric, harness and LLM-client tests (offline), kept at the project root |

## Run

Everything runs through [uv](https://docs.astral.sh/uv/); there is no `pip`, `venv` or `requirements.txt`.
Every script in `src/LoreWeaver/scripts/` is a uv command declared in `pyproject.toml`.

```bash
git clone https://github.com/MIsmail2524/LoreWeaver.git && cd LoreWeaver
uv sync                                     # creates .venv and installs the locked dependencies
uv run pytest -q                            # offline, no API key needed
echo "GROQ_API_KEY=..." > .env              # never commit .env
# or use Gemini instead of Groq: put GEMINI_API_KEY=... and LW_PROVIDER=gemini in .env,
# or pass --provider gemini (default model gemini-2.5-flash; LW_MODEL overrides it)
uv run groq-check --n 10                    # verify key, limits, output reliability
uv run loreweaver play --npc mara --system S3   # talk to an NPC (S3 commits valid actions)
uv run loreweaver run --systems S1 S2 S3 --only e02   # compare systems on one episode
uv run loreweaver run --systems S1 --variant 0        # paraphrased player lines
uv run trace-turn --episode e02 --turn 5 --system S3  # see every stage's input and output
uv run loreweaver serve --offline           # web UI with a built-in stub model, no API key
uv run loreweaver --model openai/gpt-oss-120b serve --port 8000   # web UI with the real model
```

Open http://127.0.0.1:8000/, pick S1, S2 or S3, then move, pick up and give items and talk to NPCs.
"Under the hood" shows each NPC turn: the knowledge view, rejected drafts, validator verdicts,
committed events and latency. Sessions are stored in `runs/web/loreweaver.db` plus
`runs/web/<id>_events.jsonl` and resume after a restart.

Add or change a dependency with `uv add <package>` (or `uv add --dev <package>` for tests and lint);
this edits `pyproject.toml` and `uv.lock` together. Lint with `uv run pyflakes src tests`.

Groq free tier allows 200,000 tokens/day per model, about 100–150 episode
turns, so plan full runs against that limit (see `context.md`).

Full A3 run (P4), resumable across days; each command stops cleanly at a unit boundary:

```bash
uv run p4-preflight --out runs/a3-main                       # go / no-go, no API calls
uv run loreweaver run --systems S1 S2 S3 --seeds 0 1 --out runs/a3-main \
    --stop-after-tokens 180000                               # first day
uv run loreweaver run --systems S1 S2 S3 --seeds 0 1 --out runs/a3-main \
    --resume --stop-after-tokens 180000                      # later days
uv run p4-qc runs/a3-main                                    # quality checks
uv run p4-stats runs/a3-main/turns.jsonl results/a3          # tables (incl. t8_cost), figures, stats.json, error_analysis.md
uv run p4-errors runs/a3-main/turns.jsonl results/a3         # failures grouped by cause only
```

## Status

- [x] P1 schemas, world YAML, repo layout
- [x] P2 engine, event log + replay, context builder
- [x] Deterministic validator (actions, claims, leaks, knowledge boundary)
- [x] P1 structured LLM proposals, persona prompts, claim-fidelity study (60 hand-labelled outputs)
- [x] P2 CLI, S1 baseline with stage timing, 10 episodes with ground truth, metrics, player variants
- [x] P3 reactive rules, S2 context prompts, S3 validator retry loop, validator false-positive study
- [ ] P4 A3 harness over all episodes and 2 seeds, statistics, report
  - [x] Tooling: resumable run, manifest, quality checks, statistics, tables and figures, preflight
  - [x] Freeze and tag (`a3-freeze`), first experiment: e01–e06 × S1/S2/S3, seed 0, gpt-oss-120b (`results/a3/`)
  - [x] Web game UI, cost per turn, error analysis, test-set documentation, proposal
  - [ ] Resume the run (e07–e10, seed 1), hand check
- [ ] P5 world growth (branch `p5-world-growth`)
  - [x] Lazy gossip in the engine, A4 world with Elin and Q4, knowledge ground truth, 4 starter episodes
  - [x] 30 episodes: the 10 A3 ones hold on A4, plus g01–g20 (66 turns)
  - [ ] Player-line variants, Elin read-through and smoke run on the real model (need an API key)
- [ ] A4 later phases: NLI layer, summaries, embeddings, scaling, Docker
