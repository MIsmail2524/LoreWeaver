# LoreWeaver run guide

Step-by-step commands for running, evaluating and extending the project. The project overview and results are in the [root README](../README.md).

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

## Quick start

```bash
docker compose up --build        # web UI at http://localhost:8000, offline stub model, no key
uv sync && uv run pytest -q      # tests, offline
./reproduce.sh                   # regenerates the A4 tables from results/a4/raw, no tokens
```

Real model: `GROQ_API_KEY=your-key LW_SERVE_ARGS="" docker compose up --build`.
Public deployment: https://loreweaver.up.railway.app/ (Railway, Docker build from this repo, live Gemini model `gemini-2.5-flash`; the key is a Railway variable and is not in the repo; the service falls back to the offline stub model when no key is set).
Saved demo games (S1, S2, S3 on the same scripted episodes, recorded from the A4 run) are imported at start-up from `saves/`; walkthrough in `docs/demo_script.md`, rebuild with `uv run make-saves`.
Current status: A4 evaluation done for seed 0 (405 turns); the report is `docs/report_skeleton.md`; architecture `docs/architecture.md`; AI card `docs/ai_card.md`.
CI: `.github/workflows/ci.yml` runs lint and tests on every push and pull request.

Research framing, related work and evaluation protocol:
[docs/research_overview.md](research_overview.md). Full team plan:
[docs/plan.pdf](plan.pdf).

## Remaining steps: run these on your machine or Colab

Everything that can be built and tested offline is done and merged (P5 to P9).
What is left needs an API key, network access or a GPU, which the build sandbox did not have.
Do the steps in this order. Each block is copy-paste. Lines starting with `#` are comments.

### 0. Setup (once)

```bash
git clone https://github.com/MIsmail2524/LoreWeaver.git && cd LoreWeaver
uv sync                       # add --extra models for steps 5 and 6 (sentence-transformers)
uv run pytest -q              # all tests pass offline
printf 'GROQ_API_KEY=your-key-here\n' > .env     # .env is gitignored, never commit it
uv run groq-check --n 10      # confirms the key works
```

Get a Groq key at https://console.groq.com/keys. To use Gemini instead, put
`GEMINI_API_KEY=...` and `LW_PROVIDER=gemini` in `.env`.

### 1. Check the A3 run

The repo's A3 run only holds e01 to e06 for seed 0. The A4 final run below replaces it, so you can skip A3.

### 2. Freeze and preflight

```bash
git tag a4-freeze
uv run p4-preflight --out runs/a4-main --tag a4-freeze --episodes episodes/a4_final_episodes.yaml
```

It must print GO. It makes no API calls.

### 3. The final run: 30 episodes x S1, S2, S3 x seeds 0 and 1

This is 810 turns, about 1.2M tokens. Groq's free tier gives 200k tokens per day per model, so it takes
about 6 days. Run the same two commands once a day; the run stops cleanly between units and resumes.

```bash
# day 1
uv run loreweaver --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml \
    --systems S1 S2 S3 --seeds 0 1 --out runs/a4-main --stop-after-tokens 180000
# every later day, until it says all units are complete
uv run loreweaver --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml \
    --systems S1 S2 S3 --seeds 0 1 --out runs/a4-main --resume --stop-after-tokens 180000
```

A paid key finishes it in one go: drop `--stop-after-tokens`.

### 4. Quality check, statistics, error analysis, freeze

```bash
uv run p4-qc runs/a4-main --episodes episodes/a4_final_episodes.yaml
uv run p4-stats runs/a4-main/turns.jsonl results/a4
uv run p4-errors runs/a4-main/turns.jsonl results/a4
uv run p9-cost-projection --turns runs/a4-main/turns.jsonl --out results/a4/cost_projection.md
uv run p8-freeze --run runs/a4-main              # writes runs/a4-main/freeze.json
uv run p8-freeze --run runs/a4-main --check      # later: confirms nothing changed
```

`runs/` is gitignored. Copy what you want to keep (`turns.jsonl`, `config.json`, `freeze.json`) into `results/a4/`
and commit it.

### 5. Memory ablation (S2, seed 0)

The graph baseline is the main run. About 190k tokens per mode, so one day each.

```bash
uv run loreweaver --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml \
    --systems S2 --seeds 0 --memory summary --out runs/a4-summary --stop-after-tokens 180000
uv run loreweaver --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml \
    --systems S2 --seeds 0 --memory embedding --out runs/a4-embedding --stop-after-tokens 180000
# add --resume to the same command on the next day
uv run p8-ablation runs/a4-main runs/a4-summary runs/a4-embedding --system S2 --out results/a4
```

### 6. P6: safety layers with a model

```bash
uv run p6-catch-rate data/p6_hand_written_proposals.yaml --out results/p6      # offline, already done once
uv run p6-generate-proposals --category illegal_action --count 50 --out data/p6_llm_illegal_unchecked.yaml
uv run p6-generate-proposals --category leak --count 25 --out data/p6_llm_leak_unchecked.yaml
uv run p6-generate-proposals --category contradiction --count 25 --out data/p6_llm_contradiction_unchecked.yaml
# Read every item in those three files: fix `expect` or delete it, then set `checked: true`. Then:
uv run p6-catch-rate data/p6_llm_illegal_unchecked.yaml --out results/p6
uv run p6-catch-rate data/p6_llm_leak_unchecked.yaml --out results/p6
uv run p6-catch-rate data/p6_llm_contradiction_unchecked.yaml --out results/p6

# L1 to L12 leak benchmark on the three systems
uv run loreweaver --world world/a4_world.yaml run --episodes episodes/p6_leak_benchmark.yaml \
    --systems S1 S2 S3 --seeds 0 --out runs/p6-leaks
uv run p6-leak-benchmark variants --per-probe 2        # reworded player lines to hand-check

# NLI layer (needs --extra models; downloads a small model from Hugging Face)
uv sync --extra models
uv run p6-nli-tune data/p6_nli_seed.jsonl --out results/p6     # prints the threshold
uv run p6-nli-rescore runs/p6-leaks/turns.jsonl --threshold THRESHOLD_FROM_ABOVE --out results/p6
```

### 7. P7: scale and retrieval

```bash
uv run p7-scaling-bench --sizes 4 100 500 --out results/p7                       # offline, quick
uv run p7-retrieval-compare --embedder minilm --out results/p7                   # needs --extra models
uv run p7-synthetic-world --npcs 100 --out-dir data/synthetic
uv run loreweaver --world data/synthetic/world_100.yaml run --episodes data/synthetic/episodes_100.yaml \
    --systems S2 --out runs/p7-bounded-100
uv run loreweaver --world data/synthetic/world_100.yaml run --episodes data/synthetic/episodes_100.yaml \
    --systems S2 --whole-graph --out runs/p7-whole-100
uv run loreweaver --world data/synthetic/world_100.yaml run --episodes data/synthetic/episodes_100.yaml \
    --systems S2 --scope-entities --out runs/p7-scoped-100
```

Compare the prompt tokens per turn of the three runs: the bounded one should stay flat, the whole-graph one grows.

### 8. P8: local model latency

Install Ollama from https://ollama.com, then:

```bash
ollama pull qwen2.5:7b-instruct
uv run loreweaver --provider ollama --model qwen2.5:7b-instruct --world world/a4_world.yaml run \
    --episodes episodes/a4_final_episodes.yaml --systems S3 --seeds 0 --only g01 g04 e01 --out runs/a4-local
uv run p8-latency-compare --run hosted=runs/a4-main --run local=runs/a4-local --system S3 --out results/a4
```

`OLLAMA_BASE_URL` overrides the server address (default `http://localhost:11434/v1`).

### 9. P8: human rating pilot

```bash
uv run p8-rating sample --turns runs/a4-main/turns.jsonl --count 20 --out results/a4/rating
# send rater_a.csv to one person and rater_b.csv to another; keep key.csv to yourself.
# They fill in the rate_contradiction and rate_leak columns with yes or no.
uv run p8-rating judge --dir results/a4/rating     # optional LLM judge, needs the key
uv run p8-rating agree --dir results/a4/rating     # kappa and comparison, writes agreement.md
```

### 10. P5 leftovers

Smoke run on the real model (2026-12-05, gpt-oss-120b, seed 0): g03–g20 done (`runs/a4-smoke-b`, 183 turns, QC 7 of 8; the failing
check is "clean code" because edits were uncommitted at run start). g01 and g02 were rerun in `runs/a4-smoke-a` (15 turns, QC 7 of 8) after a
resume bug deleted their first rows (fixed in `runplan.drop_incomplete_rows`, tested).
Note: `--resume` needs the identical episode list, so different `--only` sets need different `--out` directories.

Paraphrased player lines: `p2-player-variants` takes `--episodes`, `--world`, `--out`, `--only`, `--resume`, `--dry-run`; it refuses to
overwrite and saves finished episodes if the quota stops it. Done: `data/p5_player_variants.yaml`, 270 variants for all 30 episodes, unchecked (`ok: null`). Hand check: `uv run p5-handcheck build runs/a4-smoke-b --out results/a4/handcheck`;
the 40-item sheet and the model-made first pass are in `results/a4/handcheck/` and need a person.

```bash
uv run loreweaver --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml \
    --systems S3 --seeds 0 --only g01 g02 --out runs/a4-smoke       # smoke run on the real model
```

Also read the Elin lines in `world/a4_world.yaml` once for tone.

### 11. Docker

```bash
docker build -t loreweaver .
docker run --rm -p 8000:8000 loreweaver                       # stub model, open http://localhost:8000
docker run --rm -p 8000:8000 -e GROQ_API_KEY=your-key loreweaver \
    loreweaver serve --host 0.0.0.0 --port 8000               # real model
```

The Dockerfile was written but could not be built in the sandbox, so run the build once and tell me if it fails.

### 12. Fill in the report

`docs/report_skeleton.md` lists every number that still needs one of the runs above.

### Google Colab

Run each block in a cell. Colab sessions are wiped, so write runs to Google Drive.

```python
from google.colab import drive, userdata
drive.mount("/content/drive")
```

```bash
%%bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
git clone https://github.com/MIsmail2524/LoreWeaver.git /content/LoreWeaver
cd /content/LoreWeaver && uv sync --extra models
```

```python
import os
from google.colab import userdata
with open("/content/LoreWeaver/.env", "w") as handle:
    handle.write(f"GROQ_API_KEY={userdata.get('GROQ_API_KEY')}\n")   # add the key in Colab Secrets first
```

```bash
%%bash
export PATH="$HOME/.local/bin:$PATH"
cd /content/LoreWeaver
uv run loreweaver --world world/a4_world.yaml run --episodes episodes/a4_final_episodes.yaml \
    --systems S1 S2 S3 --seeds 0 1 --out /content/drive/MyDrive/loreweaver/a4-main \
    --resume --stop-after-tokens 180000
```

Use the Drive path as `--out` for every run and after-run command. On a GPU runtime the local-model step works too:
`curl -fsSL https://ollama.com/install.sh | sh`, then `ollama serve &` and step 8. Commit results from the Colab clone
only after copying them into `results/` and never commit `.env`.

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
  - [x] Full run: 414 turns, 2 seeds, QC 8/8, tables and figures regenerated (`results/a3/`)
  - [x] Report draft with worked examples (`docs/a3_report.md`)
  - [ ] Hand check: fill `results/a3/hand_check/sheet.csv` (two raters), compare with `key.csv`, then tag `a3-results`
- [ ] P5 world growth (branch `p5-world-growth`)
  - [x] Lazy gossip in the engine, A4 world with Elin and Q4, knowledge ground truth, 4 starter episodes
  - [x] 30 episodes: the 10 A3 ones hold on A4, plus g01–g20 (66 turns)
  - [x] Smoke run g03–g20 on the real model (183 turns, QC 7 of 8), Elin read-through, 40-item hand-check sheet with model-made first pass
  - [x] `p2-player-variants` generalised, resumable, tested offline
  - [x] g01 + g02 rerun; A4 player variants generated (`data/p5_player_variants.yaml`, unchecked)
  - [ ] Person confirms the hand check and sets `ok: true/false` on the variants
- [x] P6 to P9 tooling built and tested offline: safety layers, memory and scale, final set and ablation, Docker, cost projection
- [ ] Runs that need a key or network: see "Remaining steps" near the top
