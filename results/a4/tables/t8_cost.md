| System | Turns | Prompt tokens per turn (mean) | Completion tokens per turn (mean) | Cost per turn, mean (USD) | Cost per turn, p95 (USD) | Cost per 1,000 turns (USD) |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | 135 | 992 | 158 | 0.000244 | 0.000345 | 0.244 |
| S2 | 135 | 1239 | 169 | 0.000287 | 0.000378 | 0.287 |
| S3 | 135 | 1452 | 198 | 0.000336 | 0.000634 | 0.336 |
| All | 405 | 1227 | 175 | 0.000289 | 0.000553 | 0.289 |

Model: openai/gpt-oss-120b on groq. List price: $0.15 input / $0.60 output per million tokens; source https://console.groq.com/docs/models, checked 2026-11-28. The runs used free-tier API keys, so their actual cost was $0. Costs are at the provider's pay-as-you-go list price. Tokens are prompt + completion per turn, S3 regenerations and schema resamples included; a generation the provider rejected after the fact reports no usage, so turns with schema failures are slightly under-counted.

*Caption: Single-seed result (seed 0, openai/gpt-oss-120b, 405 turns): no between-seed variance; intervals and p-values come from episode resampling only.*
