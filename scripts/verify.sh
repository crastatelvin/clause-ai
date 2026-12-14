#!/usr/bin/env bash
# Run the acceptance checks for the current tree.
#
#   ./scripts/verify.sh --fast     lint + types + unit/API tests + isolation
#   ./scripts/verify.sh --full     fast + web build/test/e2e + integration tests
#   ./scripts/verify.sh --offline  offline scan + isolation contract only
#
# Steps that need a component that does not exist yet are reported as skipped,
# so this script is usable from M0 onward.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

MODE=fast
for arg in "$@"; do
  case "$arg" in
    --fast) MODE=fast ;;
    --full) MODE=full ;;
    --offline) MODE=offline ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

PY="${CLAUSE_HOME}/.venv/bin/python"
failed=0
skipped=0
declare -a FAILED_STEPS=()

step() {
  local name="$1"; shift
  printf '\n== %s\n' "$name"
  if "$@"; then
    printf '   ok\n'
  else
    printf '   FAILED\n' >&2
    failed=1
    FAILED_STEPS+=("$name")
  fi
}

skip() {
  printf '\n== %s\n   skipped (%s)\n' "$1" "$2"
  skipped=$((skipped + 1))
}

run_if_present() {
  local name="$1" tool="$2"; shift 2
  if [ -x "$tool" ]; then
    step "$name" "$tool" "$@"
  else
    skip "$name" "missing $tool"
  fi
}

if [ ! -x "$PY" ]; then
  echo "toolchain missing: run ./scripts/isolated/bootstrap_tools.sh" >&2
  exit 1
fi

step "isolation contract" "${ROOT}/scripts/isolated/verify_isolation.sh"

if [ "$MODE" = "offline" ]; then
  if [ -x "${ROOT}/scripts/isolated/offline_scan.sh" ]; then
    step "offline scan" "${ROOT}/scripts/isolated/offline_scan.sh"
  else
    skip "offline scan" "scripts/isolated/offline_scan.sh not implemented yet"
  fi
  printf '\nresult: %s\n' "$([ "$failed" -eq 0 ] && echo pass || echo fail)"
  exit "$failed"
fi

# --- static analysis --------------------------------------------------------
RUFF="${CLAUSE_HOME}/.venv/bin/ruff"
MYPY="${CLAUSE_HOME}/.venv/bin/mypy"
PYTEST="${CLAUSE_HOME}/.venv/bin/pytest"

if [ -x "$RUFF" ]; then
  step "ruff" "$RUFF" check "${ROOT}"
else
  skip "ruff" "ruff not installed"
fi

if [ -x "$MYPY" ] && [ -d "${ROOT}/engine/clauseai" ]; then
  step "mypy" "$MYPY" "${ROOT}/engine/clauseai"
else
  skip "mypy" "engine package not ready"
fi

# --- lan/tls startup guards -------------------------------------------------
lan_guards() {
  "$PY" - <<'PYCODE'
import sys
from pathlib import Path

from clauseai.config import ConfigError, SettingsLoader, load_settings

root = Path.cwd()
base = load_settings(root)
access = base.app.access

# lan without TLS must be refused
try:
    SettingsLoader(root).load({"app": {"access": {"mode": "lan"}}})
except ConfigError:
    pass
else:
    print("lan without TLS was accepted", file=sys.stderr)
    raise SystemExit(1)

# lan without a host allowlist must be refused
try:
    SettingsLoader(root).load(
        {
            "app": {
                "access": {
                    "mode": "lan",
                    "tls": {"enabled": True, "cert": "c.pem", "key": "k.pem"},
                }
            }
        }
    )
except ConfigError:
    pass
else:
    print("lan without allowed_hosts was accepted", file=sys.stderr)
    raise SystemExit(1)

# the committed default must be a safe local configuration
assert access.mode in {"loopback", "local"}, access.mode
assert base.offline is True
print(f"mode={access.mode} offline={base.offline}")
PYCODE
}

if [ -x "$PY" ]; then
  step "lan/tls guards" lan_guards
fi

# --- python tests -----------------------------------------------------------
if [ -d "${ROOT}/tests" ] && find "${ROOT}/tests" -name 'test_*.py' -print -quit | grep -q .; then
  if [ "$MODE" = "full" ]; then
    step "pytest" "$PYTEST" "${ROOT}/tests" -q
  else
    step "pytest (fast)" "$PYTEST" "${ROOT}/tests" -q -m "not slow and not llm"
  fi
else
  skip "pytest" "no tests yet"
fi

# --- legacy backend smoke ---------------------------------------------------
if [ -d "${ROOT}/tests/legacy" ]; then
  step "legacy backend tests" "$PYTEST" "${ROOT}/tests/legacy" -q
fi

# --- frontend ---------------------------------------------------------------
if [ "$MODE" = "full" ] && [ -f "${ROOT}/web/package.json" ]; then
  if [ -d "${ROOT}/web/node_modules" ]; then
    step "web lint" npm --prefix "${ROOT}/web" run lint --if-present
    step "web test" npm --prefix "${ROOT}/web" test --if-present -- --run
    step "web build" npm --prefix "${ROOT}/web" run build
    if [ -x "${ROOT}/web/node_modules/.bin/playwright" ]; then
      # CI=1 forbids .only and never reuses a stale preview server.
      step "web e2e" env CI=1 npm --prefix "${ROOT}/web" run e2e
    else
      skip "web e2e" "playwright not installed (run npm install in web/)"
    fi
  else
    skip "web build" "web/node_modules missing (run npm install in web/)"
  fi
elif [ -f "${ROOT}/web/package.json" ]; then
  skip "web build" "only in --full"
else
  skip "web build" "web/ not implemented yet"
fi

if [ "$MODE" = "full" ] && [ -x "${ROOT}/scripts/isolated/offline_scan.sh" ]; then
  step "offline scan" "${ROOT}/scripts/isolated/offline_scan.sh"
fi

printf '\n----------------------------------------\n'
printf 'mode: %s   skipped: %d\n' "$MODE" "$skipped"
if [ "$failed" -eq 0 ]; then
  printf 'result: pass\n'
else
  printf 'result: FAIL\n'
  printf 'failed steps:\n'
  for s in "${FAILED_STEPS[@]}"; do printf '  - %s\n' "$s"; done
fi
exit "$failed"
