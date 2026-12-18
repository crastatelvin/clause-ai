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

if [ "${CLAUSE_RUNTIME:-}" = "kiri" ]; then
  # Kiri's Compose build goes through buildx and cannot load the result back
  # into the daemon on 0.3.x; `kiri build` (Forge/BuildKit native) works and
  # tags the same compose image names.
  targets=(
    "deploy/Dockerfile.api clauseai-api"
    "deploy/Dockerfile.api clauseai-worker"
    "deploy/Dockerfile.web clauseai-web"
    "deploy/Dockerfile.ollama clauseai-ollama"
  )
  if [ "$DRY_RUN" -eq 1 ]; then
    for target in "${targets[@]}"; do
      read -r dockerfile image <<<"$target"
      printf '+ %s build -f %s -t %s .\n' "$CLAUSE_CONTAINER_BIN" "$dockerfile" "$image"
    done
    exit 0
  fi
  export KIRI_NATIVE_BUILD=1
  cd "$ROOT"
  for target in "${targets[@]}"; do
    read -r dockerfile image <<<"$target"
    "$CLAUSE_CONTAINER_BIN" build -f "$dockerfile" -t "$image" .
  done
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  printf '+ %s -f %s build\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE"
  exit 0
fi
"${COMPOSE[@]}" -f "$COMPOSE_FILE" build "$@"
