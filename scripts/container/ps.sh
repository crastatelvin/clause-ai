#!/usr/bin/env bash
# Show the stack's containers and health.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1
detect_compose || exit 1
if [ "$DRY_RUN" -eq 1 ]; then
  printf '+ %s -f %s ps\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE"
  exit 0
fi
"${COMPOSE[@]}" -f "$COMPOSE_FILE" ps
