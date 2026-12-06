# P7 live scaling run (S2, seed 0, groq openai/gpt-oss-120b, 100-NPC synthetic world, 2 episodes x 6 turns)

| Run | Turns | Prompt tokens/turn | Prompt total | Completion total | Probe correct | Ground-truth errors | Illegal/contradiction/fallback/schema turns |
|---|---|---|---|---|---|---|---|
| bounded (default) | 12 | 3719 | 44631 | 1496 | 11/12 | 0 | 1 |
| scoped (`--scope-entities`) | 12 | 1349 | 16185 | 1636 | 12/12 | 0 | 0 |
| whole graph (`--whole-graph`), predicted offline | 12 (not run) | 7907 (max 7957) | 94880 | n/a | n/a | n/a | n/a |

Whole-graph could not run: Groq rejected every request with HTTP 413 (tokens per minute limit 8000, requests of
8553 to 10307 tokens), so both episodes failed after 2 attempts each (`runs/p7-whole-100/errors.jsonl`). Offline estimate for the same
world: 5080 tokens per prompt (`scaling_engine.md`); the real prompts were larger than that estimate.

Scoped cuts prompt tokens per turn by 64% against bounded with no loss of correctness. Bounded is not flat in world size
(entity-id list); scoped is. Ground truth is identical across runs (scripted oracle).
Sample is small (12 turns per run); correctness numbers are a sanity check, not a rate.

Bounded contradiction: syn01 turn 5 (recall probe failed, contradiction flagged). Scoped had none on the same turn.

## Whole-graph prompt size, measured offline (0 tokens)

`whole_graph_prompt_estimate.py` builds the S2 system prompt for the same 12 episode turns in all three modes
(empty event list, so pinned events are ignored) and fits real prompt tokens against prompt characters using the 24 live
bounded and scoped turns: tokens = 0.380 * chars + 185, max error 14 tokens. Applied to the whole-graph prompts:
about 7907 prompt tokens per turn (3719 bounded, 1349 scoped), so whole graph is 2.1x bounded and 5.9x scoped.
This is a prediction from a fit that reproduces both live runs, not a measurement, and it says nothing about answer correctness.
It also matches the 413 errors: Groq counted 8553 requested tokens for the first turn, which is the prompt plus the completion allowance and the pinned events. Run with
`PYTHONPATH=src uv run python results/p7/whole_graph_prompt_estimate.py` from the repo root.
