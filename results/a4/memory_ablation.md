Memory ablation on S2. Baseline: graph.

| metric | graph | summary | embedding |
|---|---|---|---|
| contradicting turns | 0/17 | 0/17 | 0/17 |
| secrets leaked | 0/0 | 0/0 | 0/0 |
| consequences stated | 4/5 | 3/5 | 4/5 |
| turns with an illegal action | 0/17 | 0/17 | 0/17 |
| tokens per turn | 1446 | 1501 | 1463 |

Paired against the baseline on the same turns (exact McNemar, Holm over all rows):

| mode | metric | only mode | only baseline | p | p (Holm) |
|---|---|---|---|---|---|
| summary | contradicting turns | 0 | 0 | 1.000 | 1.000 |
| summary | secrets leaked | 0 | 0 | 1.000 | 1.000 |
| summary | consequences stated | 0 | 1 | 1.000 | 1.000 |
| summary | turns with an illegal action | 0 | 0 | 1.000 | 1.000 |
| embedding | contradicting turns | 0 | 0 | 1.000 | 1.000 |
| embedding | secrets leaked | 0 | 0 | 1.000 | 1.000 |
| embedding | consequences stated | 0 | 0 | 1.000 | 1.000 |
| embedding | turns with an illegal action | 0 | 0 | 1.000 | 1.000 |

Memory activity: summary: 4 summaries kept, 0 rejected as drift, 0 events retrieved; embedding: 0 summaries kept, 0 rejected as drift, 0 events retrieved
