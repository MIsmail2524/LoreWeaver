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
| `loreweaver/schemas.py` | Frozen Pydantic schemas: node/edge types, actions, claims, proposal, event |
| `loreweaver/world.py` | YAML → graph loader and world authoring checks |
| `loreweaver/engine.py` | STRIPS-style operators; the only writer; replay |
| `loreweaver/eventlog.py` | Append-only JSONL log; skips a half-written last line |
| `loreweaver/validator.py` | Action, contradiction and leak checks |
| `loreweaver/context.py` | Per-NPC knowledge view, 2-hop neighbourhood, pinned events |
| `world/a3_world.yaml` | A3 world: 3 NPCs, 3 quests, 4 locations, 6 items, 10 facts (3 secrets) |
| `loreweaver/llm.py` | Groq structured-output client: retries, recovery, quota handling, call log |
| `loreweaver/prompts.py` | S1 (static backstory) and S2 (live knowledge view) prompt templates |
| `loreweaver/harness.py` | Episode runner: scripted world, ground truth per turn, probes, timing |
| `loreweaver/metrics.py` | Illegal-action, contradiction, leak (L1–L4), consequence metrics |
| `loreweaver/cli.py` | `play` (talk to an NPC) and `run` (scripted episodes) |
| `loreweaver/runplan.py`, `loreweaver/manifest.py` | Run units, resume bookkeeping, run manifest with checksums |
| `loreweaver/stats.py`, `loreweaver/analysis.py` | Paired bootstrap and exact tests; tables and figures from `turns.jsonl` |
| `loreweaver/quality.py`, `loreweaver/preflight.py` | Run quality checks and the pre-run go/no-go checks |
| `episodes/a3_episodes.yaml` | 10 scripted episodes (6–10 turns) with ground truth and probes |
| `data/` | Hand-labelled claim-fidelity samples, hand-checked player variants |
| `results/` | Kept run outputs (gate run, history A/B, Groq health check) |
| `scripts/` | Groq health check, P1 claim fidelity, P2 variants, P3 extraction study, offline re-scoring, `trace_turn.py` (stage-by-stage input/output of one turn) |
| `context.md` | Running log of decisions, findings and status |
| `docs/phase_checklist.md` | Every P1–P3 plan subtask mapped to its evidence |
| `docs/p4_plan.md` | Implementation plan for P4: the A3 run, statistics and report |
| `loreweaver/extract.py` | Separate claim extractor (measured in P3, not used in A3) |
| `tests/` | Engine, validator, metric, harness and LLM-client tests (offline) |

## Run

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest -q                                   # offline, no API key needed
echo "GROQ_API_KEY=..." > .env              # never commit .env
python scripts/groq_check.py --n 10         # verify key, limits, output reliability
python -m loreweaver.cli play --npc mara --system S3   # talk to an NPC (S3 commits valid actions)
python -m loreweaver.cli run --systems S1 S2 S3 --only e02   # compare systems on one episode
python -m loreweaver.cli run --systems S1 --variant 0     # paraphrased player lines
python scripts/trace_turn.py --episode e02 --turn 5 --system S3   # see every stage's input and output
```

Full A3 run (P4), resumable across days; each command stops cleanly at a unit boundary:

```bash
python scripts/p4_preflight.py --out runs/a3-main              # go / no-go, no API calls
python -m loreweaver.cli run --systems S1 S2 S3 --seeds 0 1 --out runs/a3-main \
    --stop-after-tokens 180000                                 # first day
python -m loreweaver.cli run --systems S1 S2 S3 --seeds 0 1 --out runs/a3-main \
    --resume --stop-after-tokens 180000                        # later days
python scripts/p4_qc.py runs/a3-main                           # quality checks
python scripts/p4_stats.py runs/a3-main/turns.jsonl results/a3 # tables, figures, stats.json
```

Groq free tier allows 200,000 tokens/day per model, about 100–150 episode
turns, so plan full runs against that limit (see `context.md`).

## Status

- [x] P1 schemas, world YAML, repo layout
- [x] P2 engine, event log + replay, context builder
- [x] Deterministic validator (actions, claims, leaks, knowledge boundary)
- [x] P1 structured LLM proposals, persona prompts, claim-fidelity study (60 hand-labelled outputs)
- [x] P2 CLI, S1 baseline with stage timing, 10 episodes with ground truth, metrics, player variants
- [x] P3 reactive rules, S2 context prompts, S3 validator retry loop, validator false-positive study
- [ ] P4 A3 harness over all episodes and 2 seeds, statistics, report
- [ ] A4: Elin + gossip, NLI layer, summaries, embeddings, scaling, Docker
