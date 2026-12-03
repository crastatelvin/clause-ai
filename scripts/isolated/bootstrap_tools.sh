#!/usr/bin/env bash
# Bootstrap the project-local toolchain: portable uv, Python 3.12, venv, deps.
# Never uses sudo and never writes outside the repository.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

DRY_RUN=0
SKIP_DEPS=0
FORCE=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --skip-deps) SKIP_DEPS=1 ;;
    --force) FORCE=1 ;;
    -h|--help)
      echo "usage: $0 [--dry-run] [--skip-deps] [--force]"
      exit 0
      ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

log() { printf '[tools] %s\n' "$*"; }
run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '  + %s\n' "$*"
  else
    "$@"
  fi
}

mkdir -p "$CLAUSE_LOCAL/bin" "$CLAUSE_LOCAL/downloads" \
         "$CLAUSE_LOCAL/python" "$CLAUSE_CACHE_DIR/uv"

# shellcheck source=/dev/null
source "${ROOT}/tools/versions.env"

case "$(uname -m)" in
  x86_64|amd64) UV_ASSET="$UV_ASSET_X86_64"; UV_SUM="uv-x86_64.sha256" ;;
  aarch64|arm64) UV_ASSET="$UV_ASSET_AARCH64"; UV_SUM="uv-aarch64.sha256" ;;
  *) echo "unsupported architecture: $(uname -m)" >&2; exit 3 ;;
esac

UV_BIN="$CLAUSE_LOCAL/bin/uv"

install_uv() {
  if [ "$FORCE" -eq 0 ] && [ -x "$UV_BIN" ] && "$UV_BIN" --version 2>/dev/null | grep -q " ${UV_VERSION}"; then
    log "uv ${UV_VERSION} already installed"
    return
  fi
  local archive="$CLAUSE_LOCAL/downloads/$UV_ASSET"
  log "downloading uv ${UV_VERSION} (${UV_ASSET})"
  run curl -fL --retry 3 --connect-timeout 15 \
    "${UV_URL_BASE}/${UV_VERSION}/${UV_ASSET}" -o "$archive"
  log "verifying checksum"
  if [ "$DRY_RUN" -eq 0 ]; then
    ( cd "$CLAUSE_LOCAL/downloads" && sha256sum -c "${ROOT}/tools/checksums/${UV_SUM}" )
  else
    printf '  + sha256sum -c tools/checksums/%s\n' "$UV_SUM"
  fi
  log "extracting uv"
  if [ "$DRY_RUN" -eq 0 ]; then
    local tmp
    tmp="$(mktemp -d "${CLAUSE_LOCAL}/tmp.XXXXXX")"
    tar -xzf "$archive" -C "$tmp"
    install -m 0755 "$tmp/${UV_ASSET%.tar.gz}/uv" "$UV_BIN"
    rm -rf "$tmp"
  else
    printf '  + tar -xzf %s && install -m 0755 .../uv %s\n' "$archive" "$UV_BIN"
  fi
}

install_python() {
  log "installing Python 3.12 into ${UV_PYTHON_INSTALL_DIR}"
  run "$UV_BIN" python install 3.12
}

create_venv() {
  if [ "$FORCE" -eq 0 ] && [ -x "$CLAUSE_HOME/.venv/bin/python" ] \
     && "$CLAUSE_HOME/.venv/bin/python" -c 'import sys; raise SystemExit(0 if sys.version_info[:2]==(3,12) else 1)' 2>/dev/null; then
    log "venv already on Python 3.12"
    return
  fi
  log "creating .venv"
  run "$UV_BIN" venv "$CLAUSE_HOME/.venv" --python 3.12
}

install_deps() {
  if [ "$SKIP_DEPS" -eq 1 ]; then
    log "skipping Python dependencies (--skip-deps)"
    return
  fi
  log "installing engine dependencies (editable)"
  run "$UV_BIN" pip install --python "$CLAUSE_HOME/.venv/bin/python" \
    -e "${CLAUSE_HOME}/engine[api,parsing,exports,mcp,dev]"
}

install_uv
install_python
create_venv
install_deps

if [ "$DRY_RUN" -eq 0 ]; then
  log "python: $("$CLAUSE_HOME/.venv/bin/python" --version 2>&1)"
  log "uv: $("$UV_BIN" --version 2>&1)"
  log "done"
else
  log "dry run complete"
fi
