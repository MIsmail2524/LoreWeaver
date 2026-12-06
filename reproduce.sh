#!/usr/bin/env bash
# Regenerates the main A4 tables, figures and error analysis from the stored turns.
# Offline: no key, no network, no tokens. Compares the result with results/a4/.
set -euo pipefail
cd "$(dirname "$0")"

OUT="${1:-$(mktemp -d)}"
uv sync --frozen
uv run p4-stats results/a4/raw/turns.jsonl "$OUT"
uv run p4-errors results/a4/raw/turns.jsonl "$OUT"
uv run p9-cost-projection --turns results/a4/raw/turns.jsonl --out "$OUT/cost_projection.md"

echo
echo "Regenerated into $OUT. Comparing the main tables with results/a4/ (caption lines ignored):"
status=0
for t in t1_main_results t2_paired_differences t3_leak_by_level t5_s3_behaviour t8_cost; do
  if diff <(grep -v '^\*Caption' "$OUT/tables/$t.md" | sed '/^$/d') \
          <(grep -v '^\*Caption' "results/a4/tables/$t.md" | sed '/^$/d') >/dev/null; then
    echo "  $t: identical"
  else
    echo "  $t: DIFFERS"; status=1
  fi
done
exit $status
