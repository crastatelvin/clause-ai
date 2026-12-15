#!/usr/bin/env bash
# Validate compose/Dockerfiles statically, then `compose config -q` if possible.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

PY="${ROOT}/.venv/bin/python"
"${PY}" "${ROOT}/scripts/container/validate.py"

if detect_compose 2>/dev/null; then
  "${COMPOSE[@]}" -f "$COMPOSE_FILE" config -q
  printf '[ok] compose config validated by %s\n' "${COMPOSE[0]}"
else
  printf '[skip] no container runtime; static contract only\n'
fi
