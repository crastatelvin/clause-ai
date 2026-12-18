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
  CLAUSE_CONTAINER_BIN="${CLAUSE_BIN:-${CLAUSE_COMPOSE[0]}}"
  export CLAUSE_CONTAINER_BIN
  export CLAUSE_RUNTIME
  export CLAUSE_ROOTLESS="${CLAUSE_ROOTLESS:-false}"
  # Rootless Podman on an SELinux host needs a private label on bind mounts.
  if [ "${CLAUSE_RUNTIME:-}" = "podman" ] && command -v getenforce >/dev/null 2>&1 \
     && [ "$(getenforce 2>/dev/null)" = "Enforcing" ]; then
    export CLAUSE_VOLUME_SUFFIX="${CLAUSE_VOLUME_SUFFIX:-:Z}"
  fi
  return 0
}

prepare_dirs() {
  mkdir -p "${ROOT}/data/ollama" "${ROOT}/data/logs" "${ROOT}/backups"
  chmod 0700 "${ROOT}/data" "${ROOT}/data/ollama" "${ROOT}/backups" 2>/dev/null || true
}
