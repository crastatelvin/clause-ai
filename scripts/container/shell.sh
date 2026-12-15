#!/usr/bin/env bash
# Open a shell in a running service: shell.sh [api|worker|web|ollama]
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

SERVICE="${1:-api}"
DRY_RUN=0
[ "${2:-}" = "--dry-run" ] && DRY_RUN=1

case "$SERVICE" in
  api|worker|web|ollama) ;;
  *) printf 'unknown service: %s (api, worker, web, ollama)\n' "$SERVICE" >&2; exit 2 ;;
esac

detect_compose || exit 1
if [ "$DRY_RUN" -eq 1 ]; then
  printf '+ %s -f %s exec %s /bin/sh\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE" "$SERVICE"
  exit 0
fi
"${COMPOSE[@]}" -f "$COMPOSE_FILE" exec "$SERVICE" /bin/sh
