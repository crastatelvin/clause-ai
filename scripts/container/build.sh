#!/usr/bin/env bash
# Build the API, worker, web, and Ollama images from deploy/.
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
export CLAUSE_UID="${CLAUSE_UID:-$(id -u)}"
export CLAUSE_GID="${CLAUSE_GID:-$(id -g)}"
if [ "$DRY_RUN" -eq 1 ]; then
  printf '+ %s -f %s build\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE"
  exit 0
fi
"${COMPOSE[@]}" -f "$COMPOSE_FILE" build "$@"
