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
| `tests/` | Engine invariants and validator tests |

## Run

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest -q
```

## Status

- [x] P1 schemas, world YAML, repo layout
- [x] P2 engine, event log + replay, context builder
- [x] P3 deterministic validator (actions, claims, leaks)
- [ ] LLM proposal call, S1/S2/S3 prompts, retry loop
- [ ] Episode scripts, metrics, A3 harness and statistics
- [ ] A4: Elin + gossip, NLI layer, summaries, embeddings, scaling, Docker
