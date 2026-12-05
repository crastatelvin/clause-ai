#!/usr/bin/env bash
# Smoke-test the real local model path end to end.
#
#   ./scripts/isolated/smoke_llm.sh [sample_docs/sample_nda.txt]
#
# Starts nothing and installs nothing. If the provider or model is missing the
# script exits 0 with a SKIP line, so CI and first-run verification do not fail
# before onboarding. A successful run writes a JSON report under .local/reports.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

SAMPLE="${1:-${ROOT}/sample_docs/sample_nda.txt}"
if [ ! -f "$SAMPLE" ]; then
  echo "smoke: sample not found: $SAMPLE" >&2
  exit 2
fi

if [ ! -x "${CLAUSE_HOME}/.venv/bin/python" ]; then
  echo "SKIP: .venv is missing; run ./scripts/isolated/bootstrap_tools.sh"
  exit 0
fi

mkdir -p "${CLAUSE_LOCAL}/reports"
REPORT="${CLAUSE_LOCAL}/reports/smoke_report.json"

set +e
"${CLAUSE_HOME}/.venv/bin/python" - "$ROOT" "$SAMPLE" "$REPORT" <<'PY'
import sys
from pathlib import Path

from clauseai.config import SettingsLoader, find_root
from clauseai.llm.router import LLMRouter
from clauseai.models import AnalysisOptions
from clauseai.services import analyze_bytes

root = Path(sys.argv[1])
sample = Path(sys.argv[2])
output = Path(sys.argv[3])

settings = SettingsLoader(find_root(root)).load()
task = settings.task("analysis")
router = LLMRouter(settings.models)
try:
    provider = router.providers.get(task.provider)
    if provider is None:
        print(f"SKIP: provider '{task.provider}' is not configured")
        raise SystemExit(0)
    status = provider.health()
    if not status.ok:
        print(
            f"SKIP: {task.provider} is not reachable at {status.base_url} "
            f"({status.error or 'no response'})"
        )
        print("      run ./scripts/isolated/start.sh provider")
        raise SystemExit(0)
    installed = {model.id for model in provider.list_models()}
    if task.model not in installed:
        print(f"SKIP: model '{task.model}' is not installed")
        print("      run ./scripts/isolated/onboard.sh (or ollama pull)")
        raise SystemExit(0)

    report = analyze_bytes(
        sample.read_bytes(),
        sample.name,
        AnalysisOptions(use_llm=True, depth="balanced"),
        router=router,
    )
    output.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(
        f"smoke: provider={report.provenance.provider} "
        f"model={report.provenance.model} "
        f"strategy={report.coverage.strategy} "
        f"risk={report.risk_score.level} ({report.risk_score.overall}/100) "
        f"findings={len(report.risks)} "
        f"ai={report.ai_analysis.status} "
        f"duration={report.provenance.duration_ms}ms"
    )
    print(f"report: {output}")
    if report.ai_analysis.status != "ok":
        print(f"note: LLM stage returned {report.ai_analysis.status}: {report.ai_analysis.error}")
finally:
    router.close()
PY
rc=$?
set -e

if [ "$rc" -ne 0 ]; then
  echo "smoke: failed with exit code $rc" >&2
  exit "$rc"
fi
