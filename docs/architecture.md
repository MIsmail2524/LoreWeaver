# LoreWeaver architecture

## Components

```
Browser UI (src/LoreWeaver/web/index.html)
      |  HTTP + JSON
Web server (webapp.py: stdlib http.server, SQLite session store)
      |
Turn pipeline (harness.py / webapp.py)
  1. context builder (context.py)      deterministic
  2. LLM proposal (llm.py, prompts.py) AI
  3. validator (validator.py)          deterministic
  4. regenerate, max 2 retries (S3)    AI, steered by validator feedback
  5. engine commit (engine.py)         deterministic, only writer of the world
  6. event log (eventlog.py)           deterministic, append-only JSONL
      |
World graph (world.py: YAML -> NetworkX MultiDiGraph)
```

| Component | File | Responsibility | AI or deterministic |
|---|---|---|---|
| World loader | `world.py` | Reads `world/*.yaml` into a property graph: NPCs, items, locations, quests, facts with `known_by`, secrets, validity windows | deterministic |
| Context builder | `context.py` | Builds one NPC's knowledge view: what the NPC knows, a bounded 2-hop neighbourhood (physical and quest edges only, never `knows` or `trusts`), pinned recent events | deterministic |
| Prompts | `prompts.py` | S1 static backstory with instructed secrecy; S2 live knowledge view; regeneration feedback that never reveals true values | deterministic templates |
| LLM client | `llm.py` | One structured-output call returns a flat action record; converted to a typed `Proposal`. Providers: Groq, Gemini, Ollama. Every call logs model, prompt version, seed, latency, token counts, raw output | AI (gpt-oss-120b in the evaluation) |
| Validator | `validator.py` | Normalises claims, then checks actions, contradictions against live graph state, the knowledge boundary and secret leaks | deterministic |
| Engine | `engine.py` | STRIPS-style operators with preconditions and effects; commits all-or-nothing; reactive rules derive follow-up events (trust, quest unlocks) | deterministic |
| Event log | `eventlog.py` | Append-only JSONL; `Engine.replay` rebuilds the graph from it | deterministic |
| Memory | `memory.py`, `graphstore.py` | Graph memory (default), lossy summaries with a drift check, MiniLM embedding retrieval (optional), SQLite graph store | summaries and embeddings use a model; the graph does not |
| Evaluation | `harness.py`, `metrics.py`, `stats.py`, `analysis.py`, `quality.py` | Scripted episodes with per-turn ground truth, leak levels L1 to L4 and L1 to L12, consequence probes, paired bootstrap, McNemar with Holm | deterministic |

## Data model

- **Nodes:** NPC, item, location, quest, fact. **Edges:** `located_at`, `held_by`, `knows`, `trusts` (weight 0 to 1), quest requirements.
- **Fact:** text, `known_by` set, secret flag, `leak_keywords` (used by metrics only, never shown to the model), validity window tied to quest stages.
- **Proposal:** NPC id, dialogue, actions (typed), claims as `(subject, relation, object)` triples.
- **Event:** sequence number, kind, payload, optional `cause` (for derived events). Replay reproduces state.
- **Web store:** SQLite tables for sessions, turns and events (`webapp.Store`).

## Which parts use AI

Only step 2 (and the regeneration in step 4) calls a model. Whether an action is legal, whether a claim contradicts the world, whether a secret leaks,
and what the world looks like afterwards are all decided by deterministic code. The model proposes; it never writes the world.
The separate claim extractor (`extract.py`) was measured and not adopted. The NLI layer (`nli.py`) is built and tested but was not evaluated.

## Deployment

`docker compose up --build` starts the web service on port 8000 with the offline stub model. With `GROQ_API_KEY` set and `LW_SERVE_ARGS=""` it uses the real model.
Configuration comes from environment variables; `.env` is gitignored. Tests run in GitHub Actions (`.github/workflows/ci.yml`).
