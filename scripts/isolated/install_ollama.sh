#!/usr/bin/env bash
# Download and extract portable Ollama into .local/ollama. No systemd, no sudo.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"
# shellcheck source=/dev/null
source "${ROOT}/tools/versions.env"

DRY_RUN=0
FORCE=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --force) FORCE=1 ;;
    -h|--help) echo "usage: $0 [--dry-run] [--force]"; exit 0 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

log() { printf '[ollama] %s\n' "$*"; }
run() {
  if [ "$DRY_RUN" -eq 1 ]; then printf '  + %s\n' "$*"; else "$@"; fi
}

case "$(uname -m)" in
  x86_64|amd64) ASSET="$OLLAMA_ASSET_AMD64"; SUM="ollama-amd64.sha256" ;;
  aarch64|arm64) ASSET="$OLLAMA_ASSET_ARM64"; SUM="ollama-arm64.sha256" ;;
  *) echo "unsupported architecture: $(uname -m)" >&2; exit 3 ;;
esac

DEST="${CLAUSE_LOCAL}/ollama"
BIN="${DEST}/bin/ollama"
ARCHIVE="${CLAUSE_LOCAL}/downloads/${ASSET}"

if [ "$FORCE" -eq 0 ] && [ -x "$BIN" ]; then
  log "portable Ollama already installed: $("$BIN" --version 2>/dev/null || echo unknown)"
  exit 0
fi

mkdir -p "$DEST" "${CLAUSE_LOCAL}/downloads" "${CLAUSE_LOCAL}/models/ollama" "${CLAUSE_LOCAL}/home"
log "downloading Ollama ${OLLAMA_VERSION} (${ASSET})"
run curl -fL --retry 3 --connect-timeout 20 \
  "${OLLAMA_URL_BASE}/v${OLLAMA_VERSION}/${ASSET}" -o "$ARCHIVE"

log "verifying checksum"
if [ "$DRY_RUN" -eq 0 ]; then
  ( cd "${CLAUSE_LOCAL}/downloads" && sha256sum -c "${ROOT}/tools/checksums/${SUM}" )
else
  printf '  + sha256sum -c tools/checksums/%s\n' "$SUM"
fi

log "extracting into ${DEST}"
if [ "$DRY_RUN" -eq 0 ]; then
  rm -rf "${DEST:?}"/*
  tar --zstd -xf "$ARCHIVE" -C "$DEST"
  chmod 0755 "$BIN"
else
  printf '  + tar --zstd -xf %s -C %s\n' "$ARCHIVE" "$DEST"
fi

if [ "$DRY_RUN" -eq 0 ]; then
  log "installed: $("$BIN" --version 2>&1 | head -1)"
  log "run with: HOME=${CLAUSE_LOCAL}/home OLLAMA_HOST=${OLLAMA_HOST} OLLAMA_MODELS=${OLLAMA_MODELS} ${BIN} serve"
fi
