# AI Tool Declaration: LoreWeaver, AI-4009 Assignment 3

This declaration covers the AI tools used to prepare the Assignment 3 proposal and the code in this
repository, and what each tool was used for. The team reviewed all AI-generated code and text, and
every member is responsible for being able to explain it in the viva.

## Tools used to write code, documents and test material

| Tool | Used for | Evidence |
|---|---|---|
| Claude Code (Anthropic) | Code written with the team's review: the P4 run tooling (resumable run, manifest with checksums, token guard), paired statistics, analysis tables and figures, cost and error analysis, quality checks, the preflight script, the Gemini provider, the web game UI and the uv migration. | Commits authored as "Claude" (`git log --author=Claude`) and commits with a `Co-Authored-By: Claude` line (`git log --grep=Co-Authored-By`) |
| Claude Code (Anthropic) | Drafting the A3 proposal (`docs/proposal/`) and the evaluation slides: text, tables and diagrams. It also looked up current API prices, hosting prices and seed-funding programmes, checked every reference against arXiv, Crossref or the ACL Anthology, and drafted this declaration. | `docs/proposal/` |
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

## Assignment 4 additions

- Claude Code drafted the A4 report (`docs/report_skeleton.md`), architecture document, AI card, CI workflow, Compose file and the reproduction script.
- Claude made a first pass over the 40-item A4 hand-check sheet (`results/a4/handcheck/first_pass_model.csv`). It is labelled as model-made and is not a person's rating.
- Claude reviewed the LLM-generated catch-rate proposals (P6) at the owner's instruction: it dropped 14 doubtful items and set `checked: true` on the rest.
- `gpt-oss-120b` generated the A4 player-line variants (`data/p5_player_variants.yaml`, unchecked, unused) and the P6 attack proposals.

## What was not done with AI

The A3 claim-fidelity labels and the A3 hand checks of metric verdicts were made by team members. For A4, the
hand-check first pass and the review of the P6 proposals were made by an AI model, as listed above, and are
reported as such. No AI tool decides whether an NPC turn is accepted: the validator is deterministic code.

