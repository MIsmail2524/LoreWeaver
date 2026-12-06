# P7 Memory and scale: what is built, what it showed, how to run the rest

Plan tasks (see `docs/plan.pdf`): a GraphStore interface and a synthetic world generator, an engine-only
benchmark at three sizes, an end-to-end scaling run of the bounded 2-hop context against the whole graph,
NPC summaries every 6 turns with a drift check, and embedding retrieval against the graph-only memory.

| Task | Built and tested here | Needs your machine |
|------|-----------------------|--------------------|
| GraphStore + synthetic worlds | `graphstore.py` (NetworkX and SQLite backends, same answers as `context.neighbourhood`), `synthetic_world.py`, `p7-synthetic-world` | |
| Engine-only benchmark | `scaling_benchmark.py`, `p7-scaling-bench`, numbers in `results/p7/scaling_engine.md` (timed in the build sandbox, rerun on your machine for the report) | |
| End-to-end scaling run | `--context-radius`, `--whole-graph`, `--scope-entities` on `loreweaver run`; manifest records them | The runs themselves (API key) |
| Summaries and drift check | `memory.py` (`--memory summary`): rewritten every 6th turn, checked against the live graph and the event log, a drifted summary is dropped | A run with the real model and a read of the dropped summaries |
| Embedding retrieval | `memory.py` (`--memory embedding`), `retrieval_benchmark.py`, `p7-retrieval-compare` (offline hashing stand-in in `results/p7/`) | `--embedder minilm` needs the all-MiniLM-L6-v2 download |

## What the offline work already showed

1. **The prompt was not bounded.** Every S2 prompt lists the ids of every entity in the world, so at 500 NPCs 35 of its
   37 thousand characters were that list. Tokens per prompt at 4 / 100 / 500 NPCs: 671 / 2,332 / 9,328 (bounded 2-hop),
   792 / 5,080 / 23,565 (whole graph). With `--scope-entities` (only the ids the NPC can see): 634 / 779 / 790, flat.
   The default is unchanged, so A3 prompts and results are byte-identical.
2. **Each engine commit costs time linear in world size** (0.8 / 9.6 / 50 ms at 4 / 100 / 500 NPCs) because the
   validity check works on a scratch copy of the graph. Fine for game turns, but it is the next bottleneck.
3. **`context.neighbourhood` is also linear in world size** (it builds a walk graph per call), while the store query
   is flat (about 0.3 ms at every size). Switching the context builder to the store would fix it; it was left alone
   because it changes the order of edges in the prompt, which would break A3 reproducibility.
4. **Pinned events miss old events; retrieval finds them.** On 60 synthetic events (31 outside the pinned window):
   pinned recall on old events 0.00, retrieval 0.97, both 0.97 with the hashing stand-in. A real sentence model
   (`--embedder minilm`) is the number to report.
5. Summaries only summarise events, not the conversation, so the drift check has the event log to check against.
   Conversation that never changed the world is therefore not remembered by summary memory.

All of these use synthetic data or a stub model. None of them says anything about the real model's answers.

## Live run result (2026-12-06, S2, seed 0, gpt-oss-120b, 100 NPCs, 2 episodes x 6 turns)

Prompt tokens per turn: bounded 3719, scoped 1349 (-64%), whole graph could not run (Groq 413: 8.5k to 10.3k token requests exceed the 8000
tokens-per-minute limit). Correctness: bounded probe 11/12 with 1 contradiction (syn01 turn 5), scoped 12/12, 0 ground-truth errors in both.
Small sample, a sanity check only. Whole-graph prompt tokens predicted offline: 7907 per turn (fit on the live runs, max error 14), 2.1x bounded, 5.9x scoped. Details in `results/p7/scaling_live.md`. MiniLM retrieval (`results/p7/retrieval_minilm.md`, 0 tokens): recall on old events pinned 0.00, embedding 1.00, both 1.00; overall 0.23 / 0.78 / 1.00.
