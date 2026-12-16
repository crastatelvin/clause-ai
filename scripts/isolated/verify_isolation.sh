#!/usr/bin/env bash
# Fail loudly if the environment escapes the project or the loopback contract.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

fail=0
ok()   { printf '[ok]   %s\n' "$*"; }
bad()  { printf '[fail] %s\n' "$*" >&2; fail=1; }

inside() { case "$1" in "${CLAUSE_HOME}"|"${CLAUSE_HOME}"/*) return 0;; *) return 1;; esac; }

# --- interpreters and tools resolve inside the project ----------------------
PY="$(command -v python || true)"
if [ "$PY" = "${CLAUSE_HOME}/.venv/bin/python" ]; then ok "python -> .venv"; else bad "python resolves to '${PY:-none}', expected .venv/bin/python"; fi

UV="$(command -v uv || true)"
if [ "$UV" = "${CLAUSE_LOCAL}/bin/uv" ]; then ok "uv -> .local/bin/uv"; else bad "uv resolves to '${UV:-none}', expected .local/bin/uv"; fi

# --- model and data paths stay inside the project ---------------------------
for var in CLAUSE_DATA_DIR CLAUSE_LOCAL CLAUSE_MODELS_DIR OLLAMA_MODELS UV_CACHE_DIR; do
  val="${!var:-}"
  if inside "$val"; then ok "$var inside project"; else bad "$var='$val' escapes project"; fi
done

# --- provider URLs are loopback --------------------------------------------
if python - <<'PY'
import os, sys, urllib.parse
bad = []
for key in ("CLAUSE_OLLAMA_URL", "CLAUSE_LLAMACPP_URL"):
    url = os.environ.get(key, "")
    host = urllib.parse.urlparse(url).hostname
    if host not in {"127.0.0.1", "::1", "localhost"}:
        bad.append(f"{key}={url}")
host = os.environ.get("OLLAMA_HOST", "").rsplit(":", 1)[0]
if host not in {"127.0.0.1", "::1", "localhost"}:
    bad.append(f"OLLAMA_HOST={os.environ.get('OLLAMA_HOST')}")
if bad:
    print("[fail] non-loopback provider: " + ", ".join(bad), file=sys.stderr)
    raise SystemExit(1)
PY
then ok "provider URLs are loopback"; else fail=1; fi

# --- scripts do not use sudo or global installs ----------------------------
# install_runtime.sh is the one sanctioned system-wide install and only runs
# its package-manager command with --execute.
SUSPECT="$(grep -RInE '(^|[^a-zA-Z])sudo |pip install (--user|-g)|npm install -g|pnpm add -g|cargo install' \
  "${ROOT}/scripts" 2>/dev/null \
  | grep -v 'verify_isolation.sh' \
  | grep -v 'scripts/container/install_runtime.sh' \
  | grep -vE ':[0-9]+:[[:space:]]*#' || true)"
if [ -z "$SUSPECT" ]; then ok "no sudo/global installs in scripts"; else bad "forbidden install pattern:"$'\n'"$SUSPECT"; fi

KIRI_SCAN_ROOT="${CLAUSE_KIRI_SCAN_ROOT:-}"
if [ -n "$KIRI_SCAN_ROOT" ]; then
  KIRI_TARGETS=("$KIRI_SCAN_ROOT")
else
  KIRI_TARGETS=("${ROOT}/scripts" "${ROOT}/deploy")
fi
if grep -RInE 'kiri[[:space:]]+share' "${KIRI_TARGETS[@]}" 2>/dev/null \
   | grep -v 'verify_isolation.sh' | grep -q .; then
  bad "kiri share must never be used (publishes to the internet)"
else
  ok "kiri share not used"
fi

# --- no runtime writes outside the project in our code ---------------------
if [ -d "${HOME}/.clauseai" ]; then bad "found ${HOME}/.clauseai (writes must stay in project)"; else ok "no ~/.clauseai"; fi

exit "$fail"
