# AI card

One entry per AI component. Numbers are from `results/a4/` (seed 0, 405 turns, `openai/gpt-oss-120b`) unless stated.

## 1. NPC proposal model

| Field | Value |
|---|---|
| Model and version | `openai/gpt-oss-120b` on Groq (evaluation). `openai/gpt-oss-20b`, `gemini-2.5-flash` and Ollama models are supported but not evaluated in A4 |
| Settings | temperature 0.7, reasoning effort low, strict JSON schema; prompt version p3.3, regeneration version r1.0 (both logged per call) |
| Purpose | Propose an NPC's dialogue, actions and claim triples for one turn. It never writes the world |
| Data | No training or fine-tuning. Input is the persona, the NPC's knowledge view of the world graph (S2, S3) or a static backstory (S1), and the player line |
| Evaluation | 30 episodes, 135 turns per system. S1 vs S2 vs S3: illegal-action turns 0.09 / 0.09 / 0.00; contradiction turns 0.09 / 0.02 / 0.00; secret leaked 0.31 / 0.31 / 0.06; consequence propagated (lenient) 0.21 / 0.57 / 0.57 |
| Limitations | One seed, one model, one world. Under instructed secrecy the model confesses secrets under direct questions (L1, L2). Output can be a schema failure: 0 / 2 / 1 "..." fallbacks in S1 / S2 / S3 |
| Risks | Leaking a secret the player should not learn; stating a fact the NPC cannot know; hallucinated world state |
| Safeguards | Validator rejects illegal actions, contradictions, unknown facts and declared leaks (S3 regenerates up to 2 times, then a fixed fallback line). Engine is the only writer. Knowledge view hides other NPCs' secrets before generation |

## 2. Validator (deterministic, not a model)

| Field | Value |
|---|---|
| Purpose | Check each proposal against the live graph and the NPC's knowledge before anything is committed |
| Evaluation | Catch rate on fixed proposals: hand-written 33 of 33 attacks caught and 12 of 12 clean accepted; LLM-generated and reviewed 16/16 illegal, 10/10 leak, 10/10 contradiction (`results/p6/`) |
| Limitations | Works on declared claims. A paraphrased leak with no declared claim passes (2 of 35 leak probes for S3). The catch-rate sets are small and were written to test the rules, so they do not estimate the rate on unseen output |
| Risks | False accept (leak passes) is the costly error; false reject only costs a retry |
| Safeguards | Feedback to the model never states the true value; fallback line after 2 retries |

## 3. Lossy memory (optional)

| Field | Value |
|---|---|
| Models | Summary mode uses the NPC model to summarise events with a drift check; embedding mode uses `all-MiniLM-L6-v2` (local, loaded from cache) |
| Evaluation | Ablation on 17 turns (e01, g01, g04): no difference between graph, summary and embedding memory. Retrieval benchmark: recall of old events 0.00 pinned only, 1.00 with embeddings (`results/p7/retrieval_minilm.md`) |
| Limitations | The ablation episodes are too short for embedding retrieval to fire (0 events retrieved), so the ablation does not separate the modes |
| Safeguards | Summaries are never a source of facts; the drift check rejects a summary that adds claims not in the event log |

## 4. Evaluation aids

| Component | Use | Limitation |
|---|---|---|
| `gpt-oss-120b` as proposal generator | Generated attack proposals for the catch-rate test | Reviewed by the model, not by a person, at the owner's instruction; 14 doubtful items dropped |
| `gpt-oss-120b` as player-line paraphraser | 270 variants of A4 player lines | Not hand-checked (`ok: null`) and not used by any run |
| Claude (model) as hand-check rater | First pass over 40 items: 28 agree with automatic verdicts | Not a person; not independent evidence |
| NLI layer (`nli.py`) | Planned paraphrase-leak check | Built and unit-tested, not evaluated; not part of any reported result |
