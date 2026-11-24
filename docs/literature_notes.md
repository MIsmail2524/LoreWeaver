# Literature Notes

Status key: **V** = checked against the arXiv/ACL page on 2026-11-24; **R** = read from
memory of the paper, re-check the exact claim before quoting; **U** = found but not read.

## A. Closest prior work (direct competitors)

| Status | Paper | What they do | Overlap with LoreWeaver | What we add |
|---|---|---|---|---|
| V | Góngora et al., *World-State Transformations for Neuro-symbolic Interactive Storytelling* (PAYADOR line), arXiv:2605.24719, 2026 | LLM receives the symbolic world state, player input and a list of transformations; a symbolic world model executes chosen transformations subject to consistency checks. Pilot study. | Same core pattern as D1 (LLM proposes, engine commits). This is the "Gongora et al." preprint in the plan. | Per-NPC knowledge views and secrets; declared claim triples checked for contradictions and leaks; multi-turn S1/S2/S3 ablation with per-turn ground truth; leak benchmark; scaling run. |
| V | Vaucher et al., *IVIE*, arXiv:2606.13348, 2026 | LLM generates worlds; symbolic stage validates connectivity, types, solvability. | Symbolic validation of LLM output. | They validate *generation of a world*; we validate *every runtime turn*. |
| V | Shiomi et al., *Tricking LLM-Based NPCs into Spilling Secrets*, arXiv:2508.19288, 2025 | Prompt injection extracts NPC secrets even when the system prompt forbids disclosure. Single-turn, stateless, small. | Motivates D6 and the leak benchmark. Our L4 probes reuse their attack style. | Multi-turn; secrets absent from context by construction (S2/S3) vs instructed-to-hide (S1). |
| V | *Enforcing Narrative Reliability and Epistemic Pacing in LLM-Driven Detective Games via Structured Knowledge Trees*, arXiv:2609.23043, 2026 | JSON knowledge tree as ground truth; Analysis LLM picks permitted statements, Dialogue LLM speaks, Detection LLM verifies. | Ground-truth state + output verification. | Our verifier is deterministic (graph lookups), not a third LLM; our state also governs actions, not only statements. |
| U | MENTOR (ACL Findings 2026); D-SMART arXiv:2510.13363; SKG-Eval arXiv:2605.16650 | Knowledge-graph memory or evaluation for dialogue consistency. | Triple extraction per turn (SKG-Eval) parallels our claim triples. | Game actions, secrets, enforcement. |
| U | Xie et al., 2025 | Two fine-tuned LLMs: detect invalid actions, generate outcomes. | Learned validator. | Ours is rule-based, so its guarantees are checkable. |

**Huang et al., Kim et al., Mian et al.** (named in the plan): not located yet. Do not cite until found.

## B. Memory and retrieval

| Status | Paper | Key idea we use |
|---|---|---|
| R | Park et al., *Generative Agents*, UIST 2023 (arXiv:2304.03442) | Memory stream scored by recency, importance, relevance; reflection. Our pinned events are a lossless, rule-selected stream; summaries (A4) mirror reflection but are never a fact source. |
| R | Packer et al., *MemGPT*, arXiv:2310.08560 | Tiered memory, LLM-managed paging. A4 summaries. |
| R | Lewis et al., *RAG*, NeurIPS 2020 | Retrieval-conditioned generation; S2 is graph-RAG. |
| R | Edge et al., *From Local to Global: GraphRAG*, arXiv:2404.16130 | Local graph neighbourhood retrieval; our 2-hop ego graph. |
| R | Rasmussen et al., *Zep*, arXiv:2501.13956 | Temporal knowledge graph for agent memory. |
| R | Gutiérrez et al., *HippoRAG*, NeurIPS 2024 | Personalized PageRank over a KG. Optional. |
| R | Liu et al., *Lost in the Middle*, TACL 2024 | Long contexts degrade use of middle information; motivates bounded 2-hop context (RQ5). |

## C. Character knowledge boundaries

| Status | Paper | Key idea |
|---|---|---|
| V | Ahn et al., *TimeChara*, Findings ACL 2024 (arXiv:2405.18027) | Point-in-time character hallucination; 10,895 instances; GPT-4o hallucinates; **naive RAG performed worst**, so indiscriminate context hurts. Supports D6: filter the view, do not just add context. |
| R | Shao et al., *Character-LLM*, EMNLP 2023 | Trained role-play agents; "protective experiences" to refuse out-of-character knowledge. |

## D. Structured output

| Status | Paper | Key idea |
|---|---|---|
| R | Geng et al., *Grammar-Constrained Decoding for Structured NLP Tasks without Finetuning*, EMNLP 2023 | Grammar masks guarantee well-formed output. D5. |
| R | Willard & Louf, *Efficient Guided Generation for LLMs* (Outlines), arXiv:2307.09702 | FSM-indexed regex/JSON-schema decoding. |
| — | Groq structured outputs (`response_format: json_schema`, `strict: true`) on `openai/gpt-oss-*` | What we use in A3. Verified working in this repo on 2026-11-24. |

## E. Game worlds and state

| Status | Paper | Key idea |
|---|---|---|
| R | Urbanek et al., *LIGHT*, EMNLP 2019 | Crowdsourced fantasy world as a graph with speech and action. |
| R | Zhu et al., *FIREBALL*, ACL 2023 | D&D play with structured game state per utterance. |
| R | Côté et al., *TextWorld*, 2018; Ammanabrolu & Riedl, *KG-A2C*, ICLR 2020 | KG as text-game world state. |
| R | Fikes & Nilsson, *STRIPS*, AIJ 2(3-4), 1971 | Preconditions/effects for our operators. |
| R | Fowler, *Event Sourcing*, 2005 | JSONL log + replay. |

## F. Evaluation

| Status | Paper | Key idea |
|---|---|---|
| R | Dror et al., *Hitchhiker's Guide to Testing Statistical Significance in NLP*, ACL 2018 | Paired tests; bootstrap; multiple-comparison correction. |
| R | Zheng et al., *Judging LLM-as-a-Judge*, NeurIPS 2023 | Position/verbosity/self-enhancement bias. |
| R | Laban et al., *SummaC*, TACL 2022; Manakul et al., *SelfCheckGPT*, EMNLP 2023 | NLI / sampling consistency checks (A4 advisory layer). |
| R | Sandve et al., *Ten Simple Rules for Reproducible Computational Research*, PLoS CB 2013 | Log everything, pin versions. |

## Positioning statement (updated)

The "LLM proposes, symbolic engine commits" pattern is **not new** (PAYADOR/Góngora
2026). LoreWeaver's claimed contributions are therefore:
1. **Epistemic control**: per-NPC knowledge views applied before generation, compared
   directly against instructed secrecy (S1) under prompt-injection probes (Shiomi 2025).
2. **Declared claims**: dialogue carries claim triples, making contradiction and
   leak checks deterministic for declared content; claim fidelity is measured.
3. **Layer-isolating multi-turn evaluation**: S1→S2→S3 on scripted episodes with
   ground truth after every turn, plus a scaling run (A4).

Sources checked: [2605.24719](https://arxiv.org/abs/2605.24719),
[2606.13348](https://arxiv.org/abs/2606.13348),
[2508.19288](https://arxiv.org/abs/2508.19288),
[2609.23043](https://arxiv.org/abs/2609.23043),
[2405.18027](https://arxiv.org/abs/2405.18027),
[2510.13363](https://arxiv.org/html/2510.13363v1),
[2605.16650](https://arxiv.org/html/2605.16650v1).
