| Stage | S1 median / p95 (ms) | S2 median / p95 (ms) | S3 median / p95 (ms) |
| --- | --- | --- | --- |
| Turns | 40 | 40 | 40 |
| Retrieval (context builder) | -- | 5.53 / 11.2 | 5.21 / 14.9 |
| Generation (first model call) | 921 / 1467 | 1109 / 2351 | 1088 / 2125 |
| Validation | -- | -- | 0.87 / 4.78 |
| Regeneration (regenerated turns only) | -- | -- | 1058 / 2235 |
| Commit (scripted world actions) | 2.94 / 7.05 | 3.09 / 8.01 | 2.38 / 7.44 |
| End to end (sum of the stages above) | 924 / 1469 | 1120 / 2357 | 1141 / 3431 |
| Wall clock (includes rate-limit waits) | 3353 / 10744 | 9449 / 15401 | 10320 / 22581 |
