| Stage | S1 median / p95 (ms) | S2 median / p95 (ms) | S3 median / p95 (ms) |
| --- | --- | --- | --- |
| Turns | 138 | 138 | 138 |
| Retrieval (context builder) | -- | 3.90 / 8.85 | 4.05 / 10.5 |
| Generation (first model call) | 1004 / 2563 | 1037 / 2392 | 1038 / 4926 |
| Validation | -- | -- | 0.63 / 4.79 |
| Regeneration (regenerated turns only) | -- | -- | 959 / 1612 |
| Commit (scripted world actions) | 2.02 / 5.34 | 2.11 / 5.21 | 2.16 / 5.99 |
| End to end (sum of the stages above) | 1006 / 2565 | 1048 / 2401 | 1101 / 4933 |
| Wall clock (includes rate-limit waits) | 7154 / 18328 | 9935 / 26142 | 10061 / 26932 |
