#!/usr/bin/env bash
# Static scan for network egress in runtime code and configuration.
#
# Fails when a URL is not loopback and not an explicitly allowlisted
# bootstrap-only download host. Documentation and model manifests are skipped:
# they describe the system, they do not call it. Tests are not scanned because
# they deliberately contain hostile and unreachable URLs as fixtures; blocked
# egress during test runs is M6-06's job.
#
# Usage: offline_scan.sh [--verbose] [path ...]
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

VERBOSE=0
TARGETS=()
for arg in "$@"; do
  case "$arg" in
    --verbose|-v) VERBOSE=1 ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) TARGETS+=("$arg") ;;
  esac
done
if [ "${#TARGETS[@]}" -eq 0 ]; then
  for d in engine api web/src scripts config deploy skill tools; do
    [ -e "${ROOT}/${d}" ] && TARGETS+=("${ROOT}/${d}")
  done
fi

# Bootstrap-only hosts. These are contacted by install scripts, never at runtime.
ALLOW='^https?://(127\.0\.0\.1|localhost|\[::1\])([:/?#]|$)'
ALLOW+='|^https?://github\.com/(astral-sh|ollama|ggml-org)/'
ALLOW+='|^https?://objects\.githubusercontent\.com/'
ALLOW+='|^https?://(docs\.)?runkiri\.com([/?#]|$)'
ALLOW+='|^https?://(www\.)?libracoder\.com([/?#]|$)'
# Online BYOK provider presets. They are inert while app.offline=true; config
# validation still rejects any non-loopback provider URL in offline mode.
ALLOW+='|^https?://api\.openai\.com/v1([/?#]|$)'
ALLOW+='|^https?://api\.anthropic\.com/v1([/?#]|$)'
ALLOW+='|^https?://generativelanguage\.googleapis\.com/v1beta([/?#]|$)'
ALLOW+='|^https?://openrouter\.ai/api/v1([/?#]|$)'
ALLOW+='|^https?://api\.groq\.com/openai/v1([/?#]|$)'
ALLOW+='|^https?://api\.mistral\.ai/v1([/?#]|$)'
ALLOW+='|^https?://api\.deepseek\.com/v1([/?#]|$)'
ALLOW+='|^https?://api\.x\.ai/v1([/?#]|$)'
ALLOW+='|^https?://api\.together\.xyz/v1([/?#]|$)'
ALLOW+='|^https?://api\.fireworks\.ai/inference/v1([/?#]|$)'
ALLOW+='|^https?://api\.perplexity\.ai([/?#]|$)'
ALLOW+='|^https?://api\.cohere\.com/compatibility/v1([/?#]|$)'
ALLOW+='|^https?://api\.cerebras\.ai/v1([/?#]|$)'
ALLOW+='|^https?://api\.moonshot\.ai/v1([/?#]|$)'
ALLOW+='|^https?://dashscope-intl\.aliyuncs\.com/compatible-mode/v1([/?#]|$)'
ALLOW+='|^https?://open\.bigmodel\.cn/api/paas/v4([/?#]|$)'
ALLOW+='|^https?://api\.minimax\.io/v1([/?#]|$)'
ALLOW+='|^https?://api\.studio\.nebius\.ai/v1([/?#]|$)'
ALLOW+='|^https?://api\.sambanova\.ai/v1([/?#]|$)'
# XML namespace identifiers: parsed as strings, never fetched.
ALLOW+='|^https?://schemas\.openxmlformats\.org/'
# Compose service names are resolved on the internal container network.
ALLOW+='|^https?://(api|web|ollama):[0-9]+([/?#;]|$)'

URL_RE='https?://[A-Za-z0-9][A-Za-z0-9._~:/?#@!&*+,;=%-]*'

EXCLUDES=(
  --exclude-dir=.venv --exclude-dir=.local --exclude-dir=node_modules
  --exclude-dir=data --exclude-dir=.git --exclude-dir=dist --exclude-dir=.clauseai
  --exclude-dir=.pytest_cache --exclude-dir=__pycache__ --exclude-dir=.mypy_cache --exclude-dir=.ruff_cache
  --exclude-dir=tests --exclude-dir=__tests__ --exclude-dir=e2e
  --exclude=*.md --exclude=*.map --exclude=*.lock --exclude=*.log
  --exclude=*.png --exclude=*.jpg --exclude=*.woff2 --exclude=*.pdf
  --exclude=test_*.py --exclude=*_test.py
  --exclude=*.test.ts --exclude=*.test.tsx
  --exclude=*.spec.ts --exclude=*.spec.tsx
)

HITS="$(grep -RInoE "${EXCLUDES[@]}" "$URL_RE" "${TARGETS[@]}" 2>/dev/null || true)"

VIOLATIONS=""
while IFS= read -r line; do
  [ -z "$line" ] && continue
  url="$(printf '%s' "$line" | sed -E 's/^[^:]+:[0-9]+://')"
  if ! printf '%s' "$url" | grep -qE "$ALLOW"; then
    VIOLATIONS+="${line}"$'\n'
  elif [ "$VERBOSE" -eq 1 ]; then
    printf 'allowlisted  %s\n' "$line"
  fi
done <<<"$HITS"

if [ -n "${VIOLATIONS//[$'\n']/}" ]; then
  printf '[fail] non-allowlisted URL found in runtime code:\n' >&2
  printf '%s' "$VIOLATIONS" | sed 's/^/  /' >&2
  printf '\nBootstrap-only hosts are listed in scripts/isolated/offline_scan.sh.\n' >&2
  exit 1
fi

count="$(printf '%s\n' "$HITS" | grep -c . 2>/dev/null || true)"
printf '[ok] offline scan: %s URL(s) checked; loopback, bootstrap, or approved BYOK preset\n' "${count:-0}"
exit 0
