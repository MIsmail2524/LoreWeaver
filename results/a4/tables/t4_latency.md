| Stage | S1 median / p95 (ms) | S2 median / p95 (ms) | S3 median / p95 (ms) |
| --- | --- | --- | --- |
| Turns | 135 | 135 | 135 |
| Retrieval (context builder) | -- | 3.79 / 6.38 | 3.67 / 4.46 |
| Generation (first model call) | 1095 / 2200 | 1186 / 2546 | 1135 / 2464 |
| Validation | -- | -- | 0.42 / 3.15 |
| Regeneration (regenerated turns only) | -- | -- | 943 / 1859 |
| Commit (scripted world actions) | 2.03 / 4.58 | 2.06 / 4.43 | 2.07 / 4.08 |
| End to end (sum of the stages above) | 1097 / 2202 | 1195 / 2549 | 1161 / 3367 |
| Wall clock (includes rate-limit waits) | 8103 / 12700 | 10283 / 23349 | 10649 / 26657 |

*Caption: Single-seed result (seed 0, openai/gpt-oss-120b, 405 turns): no between-seed variance; intervals and p-values come from episode resampling only.*
