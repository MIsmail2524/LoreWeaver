# AI Tool Declaration: LoreWeaver, AI-4009 Assignment 3

This declaration covers the AI tools used to prepare the Assignment 3 proposal and the code in this
repository, and what each tool was used for. The team reviewed all AI-generated code and text, and
every member is responsible for being able to explain it in the viva.

## Tools used to write code, documents and test material

| Tool | Used for | Evidence |
|---|---|---|
| Claude Code (Anthropic) | 15 commits authored as "Claude" on 28 November 2026. They added the P4 run tooling (resumable run, run planning, a manifest with checksums, a token guard), paired statistics, analysis tables and figures, quality checks, the preflight script, the migration to uv with the scripts as package commands, the P4 plan (`docs/p4_plan.md`) and documentation updates. | `git log --author=Claude` |
| Claude Code (Anthropic) | Drafting the A3 proposal (`docs/proposal/proposal.html` and the PDF): text, tables and the inline SVG diagrams. It also looked up current API prices, hosting prices and seed-funding programmes, checked every reference against arXiv, Crossref or the ACL Anthology, and drafted this declaration. | `docs/proposal/` |
| `openai/gpt-oss-120b` on Groq | Generated the 138 paraphrased player lines (2 per turn) used for a robustness run. Team members checked them by hand: 124 accepted, 10 identical to the original, 4 rejected. | `src/LoreWeaver/scripts/p2_player_variants.py`, `data/p2_player_variants.yaml`, `context.md` |
| `openai/gpt-oss-120b` on Groq | Served as the separate claim extractor in the P3 claim-fidelity study. It was measured and not adopted (decision B22). | `src/LoreWeaver/extract.py`, `src/LoreWeaver/scripts/p3_extraction_fidelity.py` |

LLM-assisted test material is a recorded design decision (D12 in `docs/plan.pdf`), and its risk is
listed as a threat to validity (D10, D12 in `docs/research_overview.md`). All LLM-generated test
material is checked by hand before use.

## AI models that are part of the product (not authoring aids)

- **NPC model**: `openai/gpt-oss-20b` and `openai/gpt-oss-120b` on Groq generate NPC proposals in the
  pilots (P1 to P3) and in the A3 experiment (`gpt-oss-120b`, tag `a3-freeze`). The NPC outputs
  that were labelled for the claim-fidelity study (`data/p1_samples_v*.jsonl`) are model outputs under
  test.
- **Google Gemini**: an optional second provider for the NPC model (`LW_PROVIDER=gemini`), checked
  against the live API. It was not used to write code or text.

## What was not done with AI

All evaluation labels (claim-fidelity labels and the hand checks of metric verdicts) were made by
team members, not by an AI tool. No AI tool decides whether an NPC turn is accepted: the validator is
deterministic code.

## Personal AI tool use (each member to complete)

- Akif Jawad, 23i-0583 (GitHub AKIF-jk): [add personal AI tool use: tool and purpose, or "none"]
- Ismail Shiekh, 23i-2524 (GitHub MIsmail2524): [add personal AI tool use: tool and purpose, or "none"]
- Rayan Khan, 23i-0745 (GitHub RayanKhan-79): [add personal AI tool use: tool and purpose, or "none"]
