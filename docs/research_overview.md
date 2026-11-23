# LoreWeaver: Research Overview

## 1. Problem

LLM-driven NPCs produce fluent dialogue but have no reliable notion of game
state. Across a multi-turn episode they (a) take actions the world does not
allow (give an item they do not hold), (b) contradict established facts,
(c) leak secrets they should keep or never knew, and (d) forget consequences of
earlier turns. Prompting the model to "stay consistent" gives no guarantee.

LoreWeaver treats the LLM as a **proposer** and a symbolic world engine as the
**only writer** (D1). The world is a property graph; every turn the model returns
a typed proposal (dialogue, actions, claim triples) that a deterministic
validator accepts or rejects before anything is committed.

## 2. Research questions

| RQ | Question | Measured by |
|----|----------|-------------|
| RQ1 | Does graph-grounded context (S2) reduce contradictions and forgotten consequences versus prompt-only (S1)? | contradiction rate, consequence propagation |
| RQ2 | Does a deterministic validator with a bounded retry loop (S3) drive illegal actions and declared-claim leaks toward zero, and at what latency cost? | illegal-action rate, leak rate L1–L12, per-stage latency |
| RQ3 | Does filtering the knowledge view *before* generation (D6) prevent leaks better than instructing the model to hide secrets? | leak rate S1 vs S2 vs S3 |
| RQ4 (A4) | Do lossy memory helpers (narrative summaries, embedding retrieval) add value on top of graph retrieval without hurting correctness? | memory ablation |
| RQ5 (A4) | Does a bounded 2-hop context scale better than putting the whole graph in the prompt? | scaling run at 3 world sizes |

**Hypotheses.** H1: S2 < S1 on contradictions. H2: S3 ≈ 0 illegal actions and
declared-claim leaks; residual leaks are paraphrased (undeclared) claims. H3:
whole-graph prompts degrade with world size (Lost in the Middle); 2-hop does not.

## 3. Systems compared (D9)

- **S1 prompt-only**: persona + chat history; no graph context, no validator.
- **S2 graph-RAG + memory**: adds per-NPC knowledge view, 2-hop neighbourhood, pinned events.
- **S3 S2 + validation**: adds deterministic validator; up to 2 regenerations with the
  validator's reasons, then a safe fallback line and no world change.

## 4. Prior work and how LoreWeaver differs

| Area | Work | What it gives | Gap LoreWeaver targets |
|------|------|---------------|------------------------|
| Text-game worlds | Côté et al., *TextWorld* (2018); Urbanek et al., *LIGHT* (EMNLP 2019) | Graph/structured game worlds paired with language | Worlds are environments for agents, not a guard on a generator's output |
| Knowledge-graph state | Ammanabrolu & Riedl, *KG-A2C* (ICLR 2020) | KG as world-state belief for an RL agent | Agent-side belief, no validation of NPC dialogue |
| Game state + dialogue | Zhu et al., *FIREBALL* (ACL 2023); Zhu et al., *CALYPSO* (AIIDE 2023) | D&D state paired with utterances; LLM as DM aide | State is used as input, not enforced on output |
| Believable agents & memory | Park et al., *Generative Agents* (UIST 2023); Packer et al., *MemGPT* (2023) | Memory stream, reflection, tiered memory | Memory is lossy text; no guarantee of factual or rule consistency |
| Graph memory / retrieval | Edge et al., *GraphRAG* (2024); Rasmussen et al., *Zep* (2025); Gutiérrez et al., *HippoRAG* (NeurIPS 2024); Lewis et al., *RAG* (NeurIPS 2020) | Graph-structured retrieval for LLMs | Retrieval only; nothing checks the output against the graph |
| Character knowledge boundaries | Ahn et al., *TimeChara* (Findings ACL 2024); Shao et al., *Character-LLM* (EMNLP 2023) | Show role-play LLMs leak knowledge outside the character's view | Evaluated, not prevented by construction |
| Structured output | Geng et al., *Grammar-Constrained Decoding* (EMNLP 2023); Willard & Louf, *Outlines* (2023) | Guaranteed-parseable output | Syntax only; content legality still unchecked |
| Consistency checking | Laban et al., *SummaC* (TACL 2022); Manakul et al., *SelfCheckGPT* (EMNLP 2023); Zheng et al., *LLM-as-a-Judge* (NeurIPS 2023) | NLI / sampling / model-judge consistency | Probabilistic; used here only as an advisory layer (D8) |
| Planning formalism | Fikes & Nilsson, *STRIPS* (AIJ 1971) | Preconditions/effects | Basis for the operators |
| Event sourcing | Fowler, *Event Sourcing* (2005) | Log-as-truth, replay | Basis for reproducible episodes |

**Contribution claimed.** The combination is the novelty, not any single part:
(1) a single write path where the LLM can only *propose*; (2) knowledge views
applied *before* generation so secrets are absent, not hidden; (3) declared
claim triples that make contradiction and leak checks deterministic; (4) a
multi-turn, ground-truth-per-turn evaluation that isolates each layer
(S1→S2→S3), which single-turn role-play benchmarks cannot show.

Closest recent preprints listed in the plan (Gongora et al., Huang et al.,
Kim et al., Mian et al.) are **not yet verified**; read abstracts before citing.

## 5. Evaluation protocol

- Scripted episodes (A3: 10, A4: 30) of 6–10 turns with ground-truth state after every turn; 2 seeds.
- Metrics: illegal-action rate, contradiction rate, leak rate (L1–L4 in A3, L1–L12 in A4),
  consequence propagation, per-stage latency, cost.
- Stress sets (A4): 50 LLM-generated illegal-action proposals, 50 contradiction/leak proposals,
  all hand-checked; validator catch rate.
- Statistics: paired bootstrap CIs, Wilcoxon signed-rank (rates), McNemar (per-turn binary),
  Holm correction (Dror et al., ACL 2018). With 10 episodes, intervals are wide; say so.
- Human pilot (A4): 2 raters × ~20 turns vs LLM judgements; report agreement.
- Every run logs model name, prompt version, seed, temperature (Sandve et al., 2013).

## 6. Threats to validity

Small hand-authored world (D10) may not generalise; author bias in episodes;
LLM-written test material may be easier for LLMs (D12); the model can say
things its claim list omits — paraphrased leaks are only caught best-effort by
the A4 NLI layer.
