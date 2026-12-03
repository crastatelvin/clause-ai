#!/usr/bin/env bash
# Show where we are, what is next, and what is currently blocking progress.
# Usage: status.sh [--json]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

JSON=0
[ "${1:-}" = "--json" ] && JSON=1

STATE="${ROOT}/.clauseai/state.json"
CHECKLIST="${ROOT}/IMPLEMENTATION_CHECKLIST.md"
PY="${CLAUSE_HOME}/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"

exec "$PY" - "$ROOT" "$STATE" "$CHECKLIST" "$JSON" <<'PY'
import json
import re
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
state_path = Path(sys.argv[2])
checklist_path = Path(sys.argv[3])
as_json = sys.argv[4] == "1"


def git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, text=True, timeout=20, check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


item_re = re.compile(r"^- \[( |x|~|!)\] \*\*(M\d+-\d+)")
items = []
for line in checklist_path.read_text().splitlines():
    m = item_re.match(line)
    if m:
        items.append((m.group(2), m.group(1)))

done_markers = {"x", "~"}
completed = [i for i, mark in items if mark in done_markers]
pending = [(i, mark) for i, mark in items if mark not in done_markers]
next_item = pending[0][0] if pending else None

state = {}
if state_path.exists():
    try:
        state = json.loads(state_path.read_text())
    except json.JSONDecodeError:
        state = {}

blockers = []
if not (root / ".venv/bin/python").exists():
    blockers.append("toolchain missing: run ./scripts/isolated/bootstrap_tools.sh")
if not (root / "data").exists():
    blockers.append("data/ missing: run ./scripts/isolated/onboard.sh once it exists")
dirty = git("status", "--porcelain")
if dirty:
    blockers.append(f"working tree has {len(dirty.splitlines())} uncommitted change(s)")
branch = git("rev-parse", "--abbrev-ref", "HEAD")
if branch and branch not in {"local-first"}:
    blockers.append(f"unexpected branch '{branch}' (expected local-first)")

payload = {
    "project": state.get("project", "clause-ai"),
    "branch": branch or state.get("branch"),
    "milestone": state.get("milestone"),
    "item": state.get("item"),
    "status": state.get("status"),
    "last_commit": git("rev-parse", "--short", "HEAD") or state.get("last_commit"),
    "next_item": next_item,
    "progress": {"done": len(completed), "total": len(items)},
    "blockers": blockers,
    "completed_recent": completed[-5:],
}

if as_json:
    print(json.dumps(payload, indent=2))
    raise SystemExit(0)

print(f"project     {payload['project']}")
print(f"branch      {payload['branch']}")
print(f"milestone   {payload['milestone'] or '-'}")
print(f"in progress {payload['item'] or '-'} ({payload['status'] or '-'})")
print(f"last commit {payload['last_commit'] or '-'}")
print(f"progress    {len(completed)}/{len(items)} items done")
print(f"next        {next_item or 'all items complete'}")
if blockers:
    print("blockers")
    for b in blockers:
        print(f"  - {b}")
else:
    print("blockers    none")
PY
