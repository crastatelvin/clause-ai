#!/usr/bin/env bash
# Start/stop-status ClauseAI components as project-local background processes.
# No systemd, no sudo. PID files live in .local/run.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

DRY_RUN=0
TARGET=all
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    status|provider|api|web|all) TARGET="$arg" ;;
    -h|--help) echo "usage: $0 [--dry-run] [status|provider|api|web|all]"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

mkdir -p "$CLAUSE_RUN_DIR" "$CLAUSE_LOG_DIR" "$CLAUSE_MODELS_DIR/ollama" "$CLAUSE_LOCAL/home"
log() { printf '[start] %s\n' "$*"; }

# Detach a service from this shell's process group so it survives the caller.
detach() {
  if command -v setsid >/dev/null 2>&1; then
    setsid "$@"
  else
    "$@"
  fi
}

pid_alive() {
  local f="$1"
  [ -f "$f" ] || return 1
  local pid; pid="$(cat "$f" 2>/dev/null || true)"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

pid_of() { cat "$1" 2>/dev/null || echo "-"; }

wait_http() {
  local url="$1" tries="${2:-40}"
  [ "$DRY_RUN" -eq 1 ] && return 0
  for _ in $(seq 1 "$tries"); do
    if curl -fsS --max-time 1 "$url" >/dev/null 2>&1; then return 0; fi
    sleep 0.5
  done
  return 1
}

start_ollama() {
  local bin="${CLAUSE_LOCAL}/ollama/bin/ollama"
  local pidf="${CLAUSE_RUN_DIR}/ollama.pid"
  if pid_alive "$pidf"; then log "ollama already running (pid $(pid_of "$pidf"))"; return; fi
  if [ ! -x "$bin" ]; then log "ollama not installed (run scripts/isolated/install_ollama.sh)"; return; fi
  log "starting ollama on ${OLLAMA_HOST}"
  if [ "$DRY_RUN" -eq 0 ]; then
    HOME="${CLAUSE_LOCAL}/home" OLLAMA_HOST="${OLLAMA_HOST}" OLLAMA_MODELS="${OLLAMA_MODELS}" \
      detach "$bin" serve >"${CLAUSE_LOG_DIR}/ollama.log" 2>&1 &
    echo $! >"$pidf"
  else
    printf '  + HOME=%s OLLAMA_HOST=%s OLLAMA_MODELS=%s %s serve\n' \
      "${CLAUSE_LOCAL}/home" "$OLLAMA_HOST" "$OLLAMA_MODELS" "$bin"
  fi
  if wait_http "http://${OLLAMA_HOST}/api/version"; then log "ollama ready"; else log "ollama not ready (see ${CLAUSE_LOG_DIR}/ollama.log)"; fi
}

start_llamacpp() {
  local bin="${CLAUSE_LOCAL}/llama.cpp/llama-server"
  local model="${CLAUSE_LLAMACPP_MODEL}"
  local pidf="${CLAUSE_RUN_DIR}/llamacpp.pid"
  if pid_alive "$pidf"; then log "llama.cpp already running (pid $(pid_of "$pidf"))"; return; fi
  if [ ! -x "$bin" ]; then log "llama.cpp not installed"; return; fi
  if [ ! -f "$model" ]; then log "GGUF model missing: $model"; return; fi
  log "starting llama.cpp on 127.0.0.1:8080"
  if [ "$DRY_RUN" -eq 0 ]; then
    LD_LIBRARY_PATH="${CLAUSE_LOCAL}/llama.cpp" detach "$bin" \
      -m "$model" --host 127.0.0.1 --port 8080 -c 16384 -np 1 \
      >"${CLAUSE_LOG_DIR}/llamacpp.log" 2>&1 &
    echo $! >"$pidf"
  else
    printf '  + %s -m %s --host 127.0.0.1 --port 8080\n' "$bin" "$model"
  fi
  if wait_http "http://127.0.0.1:8080/v1/models"; then log "llama.cpp ready"; else log "llama.cpp not ready"; fi
}

start_provider() {
  case "${CLAUSE_PROVIDER:-ollama}" in
    llamacpp) start_llamacpp ;;
    none) log "provider disabled (rules-only)" ;;
    *) start_ollama ;;
  esac
}

start_api() {
  local pidf="${CLAUSE_RUN_DIR}/api.pid"
  if pid_alive "$pidf"; then log "api already running (pid $(pid_of "$pidf"))"; return; fi
  if [ ! -d "${ROOT}/engine/clauseai/api" ]; then log "engine api package missing"; return; fi
  log "starting api on ${CLAUSE_API_HOST}:${CLAUSE_API_PORT}"
  # ``python -m clauseai.api.main`` builds the app through ``create_app`` and
  # reads host/port from the settings loader (CLAUSE_API_HOST/CLAUSE_API_PORT).
  if [ "$DRY_RUN" -eq 0 ]; then
    CLAUSE_API_HOST="$CLAUSE_API_HOST" CLAUSE_API_PORT="$CLAUSE_API_PORT" \
      detach "${CLAUSE_HOME}/.venv/bin/python" -m clauseai.api.main \
      >"${CLAUSE_LOG_DIR}/api.log" 2>&1 &
    echo $! >"$pidf"
  else
    printf '  + %s -m clauseai.api.main  (CLAUSE_API_HOST=%s CLAUSE_API_PORT=%s)\n' \
      "${CLAUSE_HOME}/.venv/bin/python" "$CLAUSE_API_HOST" "$CLAUSE_API_PORT"
  fi
  if wait_http "http://${CLAUSE_API_HOST}:${CLAUSE_API_PORT}/api/v1/healthz"; then log "api ready"; else log "api not ready (see ${CLAUSE_LOG_DIR}/api.log)"; fi
}

start_web() {
  local pidf="${CLAUSE_RUN_DIR}/web.pid"
  if pid_alive "$pidf"; then log "web already running (pid $(pid_of "$pidf"))"; return; fi
  if [ ! -d "${ROOT}/web/node_modules" ]; then log "web deps missing (run pnpm install in web/)"; return; fi
  log "starting web on 127.0.0.1:${CLAUSE_WEB_PORT}"

  # Prefer pnpm when it really runs (the isolated PATH may carry a broken
  # shim), otherwise npm; both resolve to the scripts in web/package.json.
  local -a runner
  if command -v pnpm >/dev/null 2>&1 && pnpm --version >/dev/null 2>&1; then
    runner=(pnpm --dir "${ROOT}/web")
  else
    runner=(npm --prefix "${ROOT}/web" run)
  fi

  if [ "$DRY_RUN" -eq 0 ]; then
    CLAUSE_WEB_HOST=127.0.0.1 CLAUSE_WEB_PORT="$CLAUSE_WEB_PORT" BROWSER=none \
      detach "${runner[@]}" dev \
      >"${CLAUSE_LOG_DIR}/web.log" 2>&1 &
    echo $! >"$pidf"
  else
    printf '  + %s dev (CLAUSE_WEB_PORT=%s)\n' "${runner[*]}" "$CLAUSE_WEB_PORT"
  fi
  if wait_http "http://127.0.0.1:${CLAUSE_WEB_PORT}/"; then log "web ready"; else log "web not ready"; fi
}

print_status() {
  printf '%-10s %-8s %s\n' SERVICE PID STATE
  for s in ollama llamacpp api web; do
    local pidf="${CLAUSE_RUN_DIR}/${s}.pid"
    if pid_alive "$pidf"; then printf '%-10s %-8s %s\n' "$s" "$(pid_of "$pidf")" running
    else printf '%-10s %-8s %s\n' "$s" "-" stopped; fi
  done
}

case "$TARGET" in
  status) print_status ;;
  provider) start_provider ;;
  api) start_api ;;
  web) start_web ;;
  all) start_provider; start_api; start_web ;;
esac

if [ "$DRY_RUN" -eq 0 ] && [ "$TARGET" != status ]; then
  log "api: http://${CLAUSE_API_HOST}:${CLAUSE_API_PORT}"
  log "web: http://127.0.0.1:${CLAUSE_WEB_PORT}"
  log "logs: ${CLAUSE_LOG_DIR}"
fi
