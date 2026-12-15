#!/usr/bin/env bash
# Resumable first-run setup. Thin wrapper: Python owns state and messages.
#
# Usage: onboard.sh [--yes] [--json] [--dry-run] [--force] [--offline]
#                   [--skip-tools] [--skip-llm-smoke] [--runtime RUNTIME]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

PY="${ROOT}/.venv/bin/python"
if [ ! -x "$PY" ]; then
  printf '[..] project toolchain missing; bootstrapping first\n' >&2
  "${ROOT}/scripts/isolated/bootstrap_tools.sh" || {
    printf '[fail] bootstrap failed; see the message above\n' >&2
    exit 1
  }
fi

exec "${PY}" "${ROOT}/scripts/isolated/onboard.py" "$@"
