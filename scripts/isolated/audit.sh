#!/usr/bin/env bash
# Dependency and license audit: pip-audit, npm audit, docs/THIRD_PARTY.md.
#
# Writes machine-readable reports under .local/audit/ and regenerates the
# committed licence inventory. Runtime vulnerabilities exit 1; development-only
# advisories are reported as warnings. npm audit is skipped by policy because
# the web app keeps pnpm-lock.yaml and no package-lock.json.
#
# Usage: audit.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${ROOT}/.venv/bin/python"
[ -x "$PY" ] || { printf 'no .venv python at %s\n' "$PY" >&2; exit 2; }

exec "$PY" "${ROOT}/scripts/isolated/audit.py"
