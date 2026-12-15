#!/usr/bin/env bash
# Stop the stack. Bind-mounted data under data/ and backups/ is preserved.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,3p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

detect_compose || exit 1
if [ "$DRY_RUN" -eq 1 ]; then
  printf '+ %s -f %s down\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE"
  exit 0
fi
"${COMPOSE[@]}" -f "$COMPOSE_FILE" down "$@"
