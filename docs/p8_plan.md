# P8: final evaluation tooling

What can be built offline is built and tested. The runs that need a model provider are listed in the README.

| Piece | Command | Purpose |
|---|---|---|
| Final episode set | `p8-build-final-set` | e01-e10 plus g01-g20, 135 turns, written to `episodes/a4_final_episodes.yaml` |
| Memory ablation | `p8-ablation` | graph vs summary vs embedding memory, McNemar with Holm, tokens per turn |
| Local model latency | `p8-latency-compare` | side-by-side latency of runs from different providers |
| Ollama provider | `--provider ollama` | local model, no key |
| Human rating pilot | `p8-rating sample / judge / agree` | blind sheets for two raters, Cohen's kappa, comparison with automatic labels and an LLM judge |
| Freeze | `p8-freeze` | checksum manifest of results and inputs, `--check` detects later edits |

The final run is 30 episodes x 3 systems x 2 seeds = 810 turns, about 1.2M tokens.
