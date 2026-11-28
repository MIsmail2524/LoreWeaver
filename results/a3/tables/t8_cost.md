| System | Turns | Prompt tokens per turn (mean) | Completion tokens per turn (mean) | Cost per turn, mean (USD) | Cost per turn, p95 (USD) | Cost per 1,000 turns (USD) |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | 40 | 980 | 156 | 0.000240 | 0.000331 | 0.240 |
| S2 | 40 | 1212 | 171 | 0.000285 | 0.000370 | 0.285 |
| S3 | 40 | 1579 | 208 | 0.000362 | 0.000655 | 0.362 |
| All | 120 | 1257 | 178 | 0.000296 | 0.000573 | 0.296 |

Model: openai/gpt-oss-120b on groq. List price: $0.15 input / $0.60 output per million tokens; source https://console.groq.com/docs/models, checked 2026-11-28. The runs used free-tier API keys, so their actual cost was $0. Costs are at the provider's pay-as-you-go list price. Tokens are prompt + completion per turn, S3 regenerations and schema resamples included; a generation the provider rejected after the fact reports no usage, so turns with schema failures are slightly under-counted.
