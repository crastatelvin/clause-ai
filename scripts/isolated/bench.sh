#!/usr/bin/env bash
# Performance benchmark: parse, rules, mock LLM, chat on sample + 40-page doc.
#
# Writes docs/PERFORMANCE.md. Use --llm for real model latency (needs Ollama);
# the gate and normal runs use the deterministic in-process mock.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${ROOT}/.venv/bin/python"
[ -x "$PY" ] || { printf 'no .venv python at %s\n' "$PY" >&2; exit 2; }

exec "$PY" "${ROOT}/scripts/isolated/bench.py" "$@"
