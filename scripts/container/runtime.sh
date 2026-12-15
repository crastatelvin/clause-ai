# Shared runtime detection for the container scripts (sourced, not executed).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="${ROOT}/deploy/compose.yaml"

detect_compose() {
  local candidate="${CLAUSE_CONTAINER_RUNTIME:-}"
  if [ -n "$candidate" ]; then
    case "$candidate" in
      docker) COMPOSE=(docker compose) ;;
      podman) COMPOSE=(podman compose) ;;
      kiri) COMPOSE=(kiri compose) ;;
      *) echo "unknown CLAUSE_CONTAINER_RUNTIME: $candidate" >&2; return 1 ;;
    esac
    command -v "${COMPOSE[0]}" >/dev/null || { echo "missing ${COMPOSE[0]}" >&2; return 1; }
    return 0
  fi
  if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
  elif command -v podman >/dev/null && podman compose version >/dev/null 2>&1; then
    COMPOSE=(podman compose)
  elif command -v kiri >/dev/null && kiri compose version >/dev/null 2>&1; then
    COMPOSE=(kiri compose)
  else
    echo "no compose runtime found (docker, podman, or kiri); install one or set CLAUSE_CONTAINER_RUNTIME" >&2
    return 1
  fi
}

prepare_dirs() {
  mkdir -p "${ROOT}/data/ollama" "${ROOT}/backups"
  chmod 0700 "${ROOT}/data" "${ROOT}/data/ollama" "${ROOT}/backups" 2>/dev/null || true
}
