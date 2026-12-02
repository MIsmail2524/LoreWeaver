#!/usr/bin/env bash
# Offline demo: no key, no network.
set -euo pipefail

uv sync
echo "Cost projection from the recorded A3 run:"
uv run p9-cost-projection --turns results/a3/raw/turns.jsonl
echo "Web UI at http://127.0.0.1:8000 (stub model, Ctrl+C to stop)"
uv run loreweaver serve --offline
