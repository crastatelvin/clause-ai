#!/usr/bin/env bash
# Strict offline verification: static scan, blocked-egress probe, mock run.
#
# 1. Scans runtime code for non-loopback URLs (offline_scan.sh).
# 2. Runs a deliberate external connection under a socket blocker and requires
#    it to fail.
# 3. Runs the rules engine and a focused unit subset under the same blocker.
# 4. Repeats the run inside `unshare -n` when the kernel allows it.
#
# Usage: offline_check.sh [--static-only] [--quick] [--help]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

STATIC_ONLY=0
QUICK=0
for arg in "$@"; do
  case "$arg" in
    --static-only) STATIC_ONLY=1 ;;
    --quick) QUICK=1 ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

PYTHON="${ROOT}/.venv/bin/python"
[ -x "$PYTHON" ] || PYTHON="$(command -v python3)"
NO_EGRESS="${ROOT}/scripts/isolated/no_egress"
export PYTHONPATH="${NO_EGRESS}${PYTHONPATH:+:${PYTHONPATH}}"
export PYTHONDONTWRITEBYTECODE=1

step() { printf '\n== %s\n' "$*"; }
fail() { printf '[fail] %s\n' "$*" >&2; exit 1; }

step "static scan"
"${ROOT}/scripts/isolated/offline_scan.sh"

step "container contract"
"$PYTHON" "${ROOT}/scripts/container/validate.py"

if [ "$STATIC_ONLY" -eq 1 ]; then
  printf '\n[ok] static-only offline check passed\n'
  exit 0
fi

step "blocked-egress probe"
set +e
probe="$("$PYTHON" - <<'PY' 2>&1
import socket

try:
    socket.create_connection(("1.1.1.1", 80), timeout=3)
except OSError as exc:
    print(exc)
    raise SystemExit(0)
print("external connection unexpectedly succeeded")
raise SystemExit(1)
PY
)"
probe_rc=$?
set -e
[ "$probe_rc" -eq 0 ] || fail "external egress was not blocked: ${probe}"
printf '%s' "$probe" | grep -q "offline check" \
  || fail "socket blocker did not engage (got: ${probe})"
printf '[ok] external egress blocked: %s\n' "$probe"

step "rules engine with egress blocked"
"$PYTHON" -m clauseai.cli analyze "${ROOT}/sample_docs/sample_nda.txt" \
  --rules-only --quiet --json >/dev/null
printf '[ok] rules analysis completed without network access\n'

if [ "$QUICK" -eq 0 ]; then
  step "focused unit subset with egress blocked"
  "$PYTHON" -m pytest -q "${ROOT}/tests/analysis"
fi

step "sandboxed rerun"
if unshare -n true 2>/dev/null; then
  unshare -n "$PYTHON" -m clauseai.cli analyze "${ROOT}/sample_docs/sample_nda.txt" \
    --rules-only --quiet --json >/dev/null
  printf '[ok] analysis also passed inside an empty network namespace\n'
else
  printf '[skip] unshare -n is not permitted here; socket blocker covered the run\n'
fi

printf '\n[ok] strict offline check passed\n'
exit 0
