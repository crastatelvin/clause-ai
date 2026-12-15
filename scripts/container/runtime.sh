# Shared runtime detection for the container scripts (sourced, not executed).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="${ROOT}/deploy/compose.yaml"
DETECT="${ROOT}/scripts/container/detect.sh"

detect_compose() {
  local output
  if ! output="$("$DETECT" --shell 2>&1)"; then
    printf '%s\n' "$output" >&2
    return 1
  fi
  eval "$output"
  if [ -z "${CLAUSE_RUNTIME:-}" ]; then
    return 1
  fi
  COMPOSE=("${CLAUSE_COMPOSE[@]}")
  export CLAUSE_RUNTIME
  return 0
}

prepare_dirs() {
  mkdir -p "${ROOT}/data/ollama" "${ROOT}/backups"
  chmod 0700 "${ROOT}/data" "${ROOT}/data/ollama" "${ROOT}/backups" 2>/dev/null || true
}
