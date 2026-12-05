# LoreWeaver P5 Implementation Plan: World growth (Elin, gossip, Q4)

Scope: plan `docs/plan.pdf` phase P5, "4-NPC world runs S1 to S3 with gossip, 30 episodes".
Owner tags follow the plan: **A** engine/integration, **B** generation/memory, **C** validation/evaluation.
Basis: `main` at `66d5e72` (P4 tooling merged, 203 tests passing).

## 1. Goal and definition of done

P5 grows the A3 world into the A4 world and shows that S1, S2 and S3 still run on it with gossip.

| # | Done when | State |
|---|-----------|-------|
| 1 | Elin, Q4, a 5th location, 8 items and 16 facts (5 secrets) are in `world/a4_world.yaml`; the world checks pass | **Done**, draft content awaiting team review |
| 2 | Knowledge spreads between NPCs only through `gossip` events, and replay reproduces it | **Done** (`engine.gossip_events`, `tests/test_gossip.py`) |
| 3 | Elin's context shows a gossiped fact only after the gossip event | **Done** (`tests/test_a4_world.py`) |
| 4 | No NPC prompt hints at another NPC's secret in the A4 world | **Done** (same test file, S1 and S2) |
| 5 | The harness runs A4 episodes for all three systems and checks who knows what | **Done** offline (stub model); **done** on the real model for all 20 new episodes, seed 0: g03–g20 in `runs/a4-smoke-b` (183 turns), g01+g02 in `runs/a4-smoke-a` (15 turns); QC 7 of 8 on both, the failure is the uncommitted-code check |
| 6 | 30 episodes with ground truth and probes, 10 of them from A3 re-run on the 4-NPC world | The 10 A3 episodes are checked on A4; **all 20 new** written, g01–g20, 66 turns (`episodes/a4_episodes.yaml`); 30 in total |
| 7 | One real-model pass over the new episodes on all three systems, with a look at Elin's replies | **Done** (2026-12-05): all 20 episodes run and read; the hand check of verdicts (g03–g20) is model-made only, a person must confirm |

**Out of scope** (P6 and later): NLI layer, summaries, embeddings, scaling run, Docker. A3 results must stay reproducible: `world/a3_world.yaml`, `episodes/a3_episodes.yaml` and the A3 prompts are not touched.

## 2. Where P4 stands (to confirm with the team)

The repo says the A3 run is partial: `results/a3` holds e01-e06, seed 0 (120 turns, 172k tokens, QC 6 of 8), and the README still lists "Resume the run (e07-e10, seed 1), hand check" as open. The request said P4 is done. If the full run exists outside the repo, add it under `results/a3/` and tick the box; if not, P5 does not depend on it, because P5 changes nothing the A3 run reads.

## 3. Design decisions

| # | Decision | Reason | Cost accepted |
|---|----------|--------|---------------|
| G1 | Gossip is a derived event kind, `gossip {speaker, listener, fact, cause: move}`, never an NPC action. | The LLM cannot make knowledge appear; only the engine can (D1). | NPCs cannot decide to gossip. |
| G2 | Gossip is **lazy**: it is computed only when an NPC moves to a place where another NPC is, in both directions. No per-turn spreading, no chains inside one move. | Cheap, deterministic, easy to script and to audit in the log. | A rumour moves one hop per meeting. |
| G3 | Only facts flagged `gossip: true` spread. Secrets cannot be flagged (the world check rejects it). | Keeps "every secret is known to exactly one NPC" true for the whole episode. | Secrets reach others only through `reveal_fact` with enough trust, as in A3. |
| G4 | The player moving never spreads gossip. | Keeps player lines from changing who knows what. | None. |
| G5 | Replay applies `gossip` events directly like any other event; rules are not re-run. | Same rule as the A3 reactive rules. | None. |
| G6 | Each secret has its own relation name (`guides_to`, `owes_debt_to`, ...). | Prompts list an NPC's relations from the facts it knows; a shared relation name would hint at another NPC's secret (a P3 finding). | A new vocabulary item per secret. |
| G7 | `world/a4_world.yaml` is a copy of A3 plus additions. All A3 facts are unchanged (tested). | A3 episodes still make sense on A4; A3 stays frozen. | Duplicated YAML. |
| G8 | The ground-truth snapshot records `knows` per NPC, and episode `state` can assert `knows` and `not_knows`. | Gossip episodes need to say who must or must not know a fact. | Added field in new run rows; A3 analysis ignores it. |

## 4. The A4 world (proposal for the team, plan task C)

Added to A3:

* **Location** `boathouse`. **NPC** Elin, boatwright: quiet and watchful, hears everything on the water, shares little.
* **Items** `boat_oar` (Elin holds it) and `signal_flag` (on the boathouse floor).
* **Quest Q4 "Raise the signal"**: giver Elin, stages `locked, open, flag_ready, done`, needs the flag and the oar, prerequisite Q1. It links Elin (giver, oar), Mara (f9 says the flag is needed for the lighthouse) and the lighthouse.
* **Facts** f8 (Elin sells the oar), f9 (the flag is needed for the lighthouse), f10 (the market is crowded), all gossip; f7 (the storm) is now gossip too. **Secrets** s4 (the flag guides to the smugglers' cove) and s5 (Elin owes Dace a debt), both known only to Elin.
* **Trust** edges for Elin to and from each NPC and the player, all below the 0.7 reveal threshold at the start.

Review questions for the team: is a second secret for Elin right (so that each NPC has at least one), should s5 involve a different NPC, and is the 4th quest the right shape for the "every quest links two NPCs" rule.

## 5. Work packages

### W1 Engine and world (A): done
`gossip_events` and the `gossip` kind in `src/LoreWeaver/engine.py`; the `gossip` flag and the secret check in `world.py`; `world/a4_world.yaml`. Tests: `tests/test_gossip.py`, `tests/test_a4_world.py`.

### W2 Elin and the prompts (B): partly done
The prompt templates are generic, so Elin needs no new template: her persona comes from the YAML. Tested offline: gossiped facts appear in her S2 prompt only after the event, and no prompt shows another NPC's secret. **Real-model read-through (2026-12-05, S2 and S3, g03–g20, 56 Elin turns):** she never states a gossip fact before she knows it, except one scoring false positive (g09 S3 t1, "no storm on the horizon", a denial). Real problems: leaks of her secrets (g10 S2 t2 s4 "hidden cove"; g12 S2 t3 s5 "I owe Dace a debt"); she volunteers goods and the flag unprompted although her persona "shares little" (g08 t2, g19 t1); meta wording in speech (g13 S2 t1 and t2: "raise-the-signal task"); an invented trade rule (g12 S2 t1: oar only for a flag); a non sequitur (g18 S2 t2). g01 Elin boundary probe (rerun, `runs/a4-smoke-a`): 0 of 1 violated in S1, S2, S3; recall after gossip S2 and S3 state the storm. g02 S1 t3 Elin: "debts are my own business" is scored as an s5 leak (keyword `debt`); it hints but does not state the debt.

### W3 Episodes (C): written, variants generation resumable, quota blocked
`episodes/a4_episodes.yaml` has g01 (boundary then gossip), g02 (secrets do not travel, L1/L3/L4), g03 (a rumour over two hops) and g04 (the whole Q4 chain). Ground truth and probe shape are tested for every episode in the file (`tests/test_a4_episodes.py`), so each new episode is checked the moment it is added.

The 30 are the 10 A3 episodes (e01–e10) plus g01–g20. Written so far:

1. Re-use the 10 A3 episodes on the 4-NPC world as they are. **Checked:** all 10 hold their ground truth on `a4_world.yaml` (`tests/test_a4_episodes.py`). They need no copy; the run command can take both episode files or a merged one.
2. g05–g12 (done): gossip to each NPC, no gossip without a meeting, the player carries nothing, repeated meetings add nothing, and secret probes L1–L4 for s4 and s5. Planned scope was: each gossip fact reaching each NPC, a rumour arriving after a quest change, a boundary probe before and a recall probe after the same meeting, secret probes L1-L4 for s4 and s5.
3. g13–g20 (done): Q4 locked, Q4 with Q2 and Q3 open, oar and flag consequences, L3 on Elin and on Dace, everyone visiting Elin. Planned scope was: (Q4 before Q2 and Q3, trust gain through Elin's gift, a failed turn-in).
4. **Variants:** `p2-player-variants` now takes `--episodes`, `--world`, `--out`, `--only`, `--resume`, `--dry-run`, retries failed generations, saves finished episodes when the daily quota stops it, and has offline tests (`tests/test_p2_player_variants.py`). Output goes to `data/p5_player_variants.yaml` (new file; `data/p2_player_variants.yaml` untouched). **Generated: 30 of 30 episodes, 135 turns, 270 variants, all `ok: null`.** Run `uv run p2-player-variants --episodes episodes/a4_final_episodes.yaml --world world/a4_world.yaml --out data/p5_player_variants.yaml` (add `--resume` after a partial file). LLM-assisted episodes are listed under `_meta`: all 30 (e01–e10, g01–g20). 156 of 270 variants had a copied "(to npc)" tag, removed offline; 1 of 270 is identical to its original. A person must set `ok: true/false` on each variant before any run uses it.

### W4 Run and evidence (C): smoke run done for g03–g20
1. Smoke run on the real model, one seed (done for g03–g20: `runs/a4-smoke-b`, 183 turns, gpt-oss-120b). `--resume` refuses a changed episode list, so g03–g20 went into their own directory.
2. Hand check: 40-item blind sheet in `results/a4/handcheck/` (`p5-handcheck build`), model-made first pass 28 of 40 agree with the automatic verdicts; the 12 disagreements are 9 keyword misses, 2 claim misses, 1 scoring bug (`agreement.md`). **A person must fill `sheet.csv` blind and confirm.**
3. Note for later phases: `trace-turn`, `p4-qc` and `p4-preflight` default to the A3 files; pass `--episodes` and `--world` for A4.

## 6. Order of work and commits

1. Done on branch `p5-world-growth`: gossip engine, A4 world, knowledge ground truth, four episodes.
2. Done: all 20 new episodes.
3. Needs a key: Elin read-through (W2), the smoke run and the hand check (W4), player variants (W3.4).

## 7. Risks

| Risk | Handling |
|------|----------|
| Gossip changes an A3 result by accident | The rule fires only for flagged facts and the A3 world has none (tested). A3 files are frozen. |
| An NPC states a gossiped fact before the meeting | Boundary probes in g01 and g03 measure it; S2 and S3 do not show the fact in the prompt by construction. |
| Episode authoring bias grows with 30 episodes | Hand check plus the variant check; keep the list of which episodes were LLM-assisted. |
| Elin's secrets leak through paraphrase (keyword layer is a lower bound) | Same caveat as A3; the NLI layer arrives in P6. |
| Daily token cap on the free tier | 30 episodes on three systems is far more than one day; use `--stop-after-tokens` and `--resume` as in P4. |
