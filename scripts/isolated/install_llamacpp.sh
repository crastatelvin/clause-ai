#!/usr/bin/env bash
# Download and extract portable llama.cpp into .local/llama.cpp. No sudo.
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

log() { printf '[llama.cpp] %s\n' "$*"; }
run() {
  if [ "$DRY_RUN" -eq 1 ]; then printf '  + %s\n' "$*"; else "$@"; fi
}

case "$(uname -m)" in
  x86_64|amd64) ASSET="$LLAMA_ASSET_X86_64"; SUM="llama-x64.sha256" ;;
  aarch64|arm64) ASSET="$LLAMA_ASSET_AARCH64"; SUM="llama-arm64.sha256" ;;
  *) echo "unsupported architecture: $(uname -m)" >&2; exit 3 ;;
esac

DEST="${CLAUSE_LOCAL}/llama.cpp"
ARCHIVE="${CLAUSE_LOCAL}/downloads/${ASSET}"

if [ "$FORCE" -eq 0 ] && [ -x "${DEST}/llama-server" ]; then
  log "portable llama.cpp already installed"
  exit 0
fi

mkdir -p "$DEST" "${CLAUSE_LOCAL}/downloads" "${CLAUSE_MODELS_DIR}/gguf"
log "downloading llama.cpp ${LLAMA_VERSION} (${ASSET})"
run curl -fL --retry 3 --connect-timeout 20 \
  "${LLAMA_URL_BASE}/${LLAMA_VERSION}/${ASSET}" -o "$ARCHIVE"

log "verifying checksum"
if [ "$DRY_RUN" -eq 0 ]; then
  ( cd "${CLAUSE_LOCAL}/downloads" && sha256sum -c "${ROOT}/tools/checksums/${SUM}" )
else
  printf '  + sha256sum -c tools/checksums/%s\n' "$SUM"
fi

log "extracting into ${DEST}"
if [ "$DRY_RUN" -eq 0 ]; then
  tmp="$(mktemp -d "${CLAUSE_LOCAL}/tmp.XXXXXX")"
  tar -xzf "$ARCHIVE" -C "$tmp"
  rm -rf "${DEST:?}"/*
  # Archives place binaries at the root or under a single versioned folder.
  if [ -x "${tmp}/llama-server" ]; then
    cp -a "$tmp"/. "$DEST"/
  else
    inner="$(find "$tmp" -maxdepth 2 -type f -name llama-server -printf '%h\n' | head -1)"
    if [ -z "$inner" ]; then
      echo "llama-server not found in archive" >&2
      rm -rf "$tmp"
      exit 4
    fi
    cp -a "${inner}"/. "$DEST"/
  fi
  rm -rf "$tmp"
  chmod 0755 "${DEST}/llama-server"
else
  printf '  + tar -xzf %s -C tmp && locate llama-server && cp -a ... %s\n' "$ARCHIVE" "$DEST"
fi

if [ "$DRY_RUN" -eq 0 ]; then
  log "installed: ${DEST}/llama-server"
  log "run with: LD_LIBRARY_PATH=${DEST} ${DEST}/llama-server -m ${CLAUSE_LLAMACPP_MODEL} --host 127.0.0.1 --port 8080"
fi
