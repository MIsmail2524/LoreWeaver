| System | Turns | Prompt tokens per turn (mean) | Completion tokens per turn (mean) | Cost per turn, mean (USD) | Cost per turn, p95 (USD) | Cost per 1,000 turns (USD) |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | 138 | 955 | 158 | 0.000238 | 0.000332 | 0.238 |
| S2 | 138 | 1201 | 165 | 0.000279 | 0.000392 | 0.279 |
| S3 | 138 | 1489 | 192 | 0.000338 | 0.000651 | 0.338 |
| All | 414 | 1215 | 171 | 0.000285 | 0.000567 | 0.285 |

Model: openai/gpt-oss-120b on groq. List price: $0.15 input / $0.60 output per million tokens; source https://console.groq.com/docs/models, checked 2026-11-28. The runs used free-tier API keys, so their actual cost was $0. Costs are at the provider's pay-as-you-go list price. Tokens are prompt + completion per turn, S3 regenerations and schema resamples included; a generation the provider rejected after the fact reports no usage, so turns with schema failures are slightly under-counted.
