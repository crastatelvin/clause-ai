#!/usr/bin/env bash
# Follow logs: logs.sh [service] [--tail N] [--dry-run]
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

SERVICE=""
TAIL="200"
DRY_RUN=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --tail) TAIL="${2:?--tail needs a number}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,3p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) printf 'unknown argument: %s\n' "$1" >&2; exit 2 ;;
    *) SERVICE="$1"; shift ;;
  esac
done

detect_compose || exit 1
if [ "$DRY_RUN" -eq 1 ]; then
  printf '+ %s -f %s logs -f --tail %s %s\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE" "$TAIL" "$SERVICE"
  exit 0
fi
"${COMPOSE[@]}" -f "$COMPOSE_FILE" logs -f --tail "$TAIL" $SERVICE
