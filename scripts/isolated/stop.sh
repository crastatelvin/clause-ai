#!/usr/bin/env bash
# Stop ClauseAI background processes started by start.sh. No systemd.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) echo "usage: $0 [--dry-run]"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

log() { printf '[stop] %s\n' "$*"; }

stop_one() {
  local name="$1" pidf="$2"
  if [ ! -f "$pidf" ]; then log "$name not running"; return; fi
  local pid; pid="$(cat "$pidf" 2>/dev/null || true)"
  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    log "$name stale pid file"; rm -f "$pidf"; return
  fi
  log "stopping $name (pid $pid)"
  if [ "$DRY_RUN" -eq 0 ]; then
    kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.25
    done
    kill -KILL "$pid" 2>/dev/null || true
    rm -f "$pidf"
  fi
}

# Reverse dependency order.
stop_one web "${CLAUSE_RUN_DIR}/web.pid"
stop_one api "${CLAUSE_RUN_DIR}/api.pid"
stop_one llamacpp "${CLAUSE_RUN_DIR}/llamacpp.pid"
stop_one ollama "${CLAUSE_RUN_DIR}/ollama.pid"

log "done"
