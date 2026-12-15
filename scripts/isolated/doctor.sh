#!/usr/bin/env bash
# Environment doctor: toolchain, data, ports, provider, models, database.
# Usage: doctor.sh [--json] [--strict]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

JSON=0
STRICT=0
for arg in "$@"; do
  case "$arg" in
    --json) JSON=1 ;;
    --strict) STRICT=1 ;;
    -h|--help) sed -n '2,3p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT

add() { printf '%s|%s|%s\n' "$1" "$2" "$3" >>"$TMP"; }

check() {
  local name="$1" status="$2" detail="$3"
  add "$name" "$status" "$detail"
}

# --- python / venv ----------------------------------------------------------
if [ -x "${CLAUSE_HOME}/.venv/bin/python" ]; then
  pyver="$("${CLAUSE_HOME}/.venv/bin/python" --version 2>&1)"
  case "$pyver" in
    "Python 3.12"*) check venv ok "$pyver" ;;
    *) check venv warn "$pyver (expected 3.12)" ;;
  esac
  if "${CLAUSE_HOME}/.venv/bin/python" -c 'import clauseai, pydantic, fastapi' 2>/dev/null; then
    check deps ok "clauseai, pydantic, fastapi importable"
  else
    check deps fail "core imports failed; run scripts/isolated/bootstrap_tools.sh"
  fi
else
  check venv fail ".venv missing; run scripts/isolated/bootstrap_tools.sh"
  check deps fail "no venv"
fi

# --- sqlite fts5 -----------------------------------------------------------
if "${CLAUSE_HOME}/.venv/bin/python" - <<'PY' >/dev/null 2>&1
import sqlite3
c = sqlite3.connect(":memory:")
c.execute("create virtual table t using fts5(x)")
PY
then
  check sqlite ok "FTS5 available"
else
  check sqlite fail "SQLite FTS5 unavailable; install a Python build with FTS5"
fi

# --- data dir / disk -------------------------------------------------------
if mkdir -p "$CLAUSE_DATA_DIR" 2>/dev/null && [ -w "$CLAUSE_DATA_DIR" ]; then
  check data ok "$CLAUSE_DATA_DIR writable"
else
  check data fail "$CLAUSE_DATA_DIR not writable"
fi
free_gb="$(df -Pk "$CLAUSE_HOME" | awk 'NR==2 {printf "%.1f", $4/1048576}')"
if awk -v g="$free_gb" 'BEGIN {exit !(g >= 2)}'; then
  check disk ok "${free_gb} GB free"
else
  check disk warn "${free_gb} GB free (need >= 2 GB); remove old backups or models"
fi

# --- ports -----------------------------------------------------------------
port_check() {
  local name="$1" host="$2" port="$3" pidf="$4"
  if "${CLAUSE_HOME}/.venv/bin/python" - "$host" "$port" <<'PY'
import socket, sys
s = socket.socket()
try:
    s.bind((sys.argv[1], int(sys.argv[2])))
except OSError:
    raise SystemExit(1)
finally:
    s.close()
PY
  then
    check "$name" ok "port $port free"
  elif [ -f "$pidf" ] && kill -0 "$(cat "$pidf" 2>/dev/null || echo 0)" 2>/dev/null \
       && { [ "$name" = "api" ] && curl -fsS --max-time 1 "http://${host}:${port}/api/v1/healthz" >/dev/null 2>&1 \
            || [ "$name" = "web" ] && curl -fsS --max-time 1 "http://${host}:${port}/" >/dev/null 2>&1; }; then
    check "$name" ok "port $port owned by pid $(cat "$pidf")"
  else
    check "$name" warn "port $port in use; stop the process or change the port in config/app.yaml"
  fi
}
port_check api "$CLAUSE_API_HOST" "$CLAUSE_API_PORT" "${CLAUSE_RUN_DIR}/api.pid"
port_check web "127.0.0.1" "$CLAUSE_WEB_PORT" "${CLAUSE_RUN_DIR}/web.pid"

# --- provider --------------------------------------------------------------
provider_ok=0
if curl -fsS --max-time 2 "http://${OLLAMA_HOST}/api/version" >/dev/null 2>&1; then
  ver="$(curl -fsS --max-time 2 "http://${OLLAMA_HOST}/api/version" | tr -d '\n')"
  check provider ok "ollama ${ver}"
  provider_ok=1
elif curl -fsS --max-time 2 "http://127.0.0.1:8080/v1/models" >/dev/null 2>&1; then
  check provider ok "llama.cpp /v1/models reachable"
  provider_ok=1
else
  check provider warn "no provider reachable; run make provider (rules-only still works)"
fi

# --- models -----------------------------------------------------------------
if [ "$provider_ok" -eq 1 ] && curl -fsS --max-time 3 "http://${OLLAMA_HOST}/api/tags" 2>/dev/null | grep -q '"name"'; then
  check models ok "ollama has at least one model"
elif [ -d "$OLLAMA_MODELS" ] && find "$OLLAMA_MODELS" -mindepth 1 -maxdepth 1 | grep -q .; then
  check models ok "model directory populated"
else
  check models warn "no local model installed; run make provider or scripts/isolated/onboard.sh (rules-only works)"
fi

# --- database --------------------------------------------------------------
DB="${CLAUSE_DATA_DIR}/clauseai.db"
if [ -f "$DB" ]; then
  if "${CLAUSE_HOME}/.venv/bin/python" - "$DB" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
assert c.execute("pragma integrity_check").fetchone()[0] == "ok"
PY
  then check database ok "integrity_check ok"
  else check database fail "integrity_check failed"
  fi
else
  check database ok "not created yet"
fi

# --- config ----------------------------------------------------------------
if grep -RInE 'https?://' "${CLAUSE_CONFIG_DIR}" 2>/dev/null \
   | grep -vE '127\.0\.0\.1|localhost|::1' | grep -q .; then
  check config warn "non-loopback URL found in config/"
else
  check config ok "config has no external URLs"
fi

# --- output ----------------------------------------------------------------
if [ "$JSON" -eq 1 ]; then
  "${CLAUSE_HOME}/.venv/bin/python" - "$TMP" "$STRICT" <<'PY'
import json, sys
strict = sys.argv[2] == "1"
checks = []
with open(sys.argv[1]) as fh:
    for line in fh:
        name, status, detail = line.rstrip("\n").split("|", 2)
        checks.append({"name": name, "status": status, "detail": detail})
rank = {"ok": 0, "warn": 1, "fail": 2}
allowed = {"ok"} if strict else {"ok", "warn"}
ok = all(c["status"] in allowed for c in checks)
print(json.dumps({"ok": ok, "strict": strict, "checks": checks}, indent=2))
PY
else
  while IFS='|' read -r name status detail; do
    printf '%-10s %-5s %s\n' "$name" "$status" "$detail"
  done <"$TMP"
fi

if grep -q '|fail|' "$TMP"; then exit 1; fi
if [ "$STRICT" -eq 1 ] && grep -q '|warn|' "$TMP"; then
  printf 'strict mode: %s warning(s) treated as failures\n' "$(grep -c '|warn|' "$TMP")" >&2
  exit 1
fi
