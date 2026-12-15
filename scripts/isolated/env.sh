#!/usr/bin/env bash
# ClauseAI isolated environment contract.
# Source this file; do not execute it.
#
#   source scripts/isolated/env.sh
#
# Everything resolves inside the repository. No sudo, no global installs.

# --- locate repo root -------------------------------------------------------
if [ -n "${BASH_SOURCE[0]:-}" ]; then
  _clause_script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
else
  _clause_script_dir="$(pwd)"
fi
CLAUSE_HOME="$(cd "${_clause_script_dir}/../.." && pwd)"
export CLAUSE_HOME

# --- safety guards ----------------------------------------------------------
if [ "$(id -u)" -eq 0 ]; then
  echo "ClauseAI: refusing to run as root. Use your normal user; no sudo." >&2
  return 1 2>/dev/null || exit 1
fi

_clause_inside() {
  case "$1" in
    "${CLAUSE_HOME}"|"${CLAUSE_HOME}"/*) return 0 ;;
    *) return 1 ;;
  esac
}

export CLAUSE_LOCAL="${CLAUSE_HOME}/.local"
export CLAUSE_DATA_DIR="${CLAUSE_DATA_DIR:-${CLAUSE_HOME}/data}"
export CLAUSE_CONFIG_DIR="${CLAUSE_CONFIG_DIR:-${CLAUSE_HOME}/config}"
export CLAUSE_CACHE_DIR="${CLAUSE_LOCAL}/cache"
export CLAUSE_LOG_DIR="${CLAUSE_LOCAL}/logs"
export CLAUSE_RUN_DIR="${CLAUSE_LOCAL}/run"
export CLAUSE_MODELS_DIR="${CLAUSE_LOCAL}/models"
export CLAUSE_BACKUP_DIR="${CLAUSE_HOME}/backups"

for _p in "$CLAUSE_LOCAL" "$CLAUSE_DATA_DIR" "$CLAUSE_CONFIG_DIR" \
          "$CLAUSE_CACHE_DIR" "$CLAUSE_LOG_DIR" "$CLAUSE_RUN_DIR" \
          "$CLAUSE_MODELS_DIR" "$CLAUSE_BACKUP_DIR"; do
  if ! _clause_inside "$_p"; then
    echo "ClauseAI: path escapes project root: $_p" >&2
    return 1 2>/dev/null || exit 1
  fi
done

# --- offline and paths ------------------------------------------------------
export CLAUSE_OFFLINE="${CLAUSE_OFFLINE:-1}"
export PATH="${CLAUSE_LOCAL}/bin:${CLAUSE_HOME}/.venv/bin:${PATH}"

export UV_PYTHON_INSTALL_DIR="${CLAUSE_LOCAL}/python"
export UV_CACHE_DIR="${CLAUSE_CACHE_DIR}/uv"
export UV_NO_MODIFY_PATH=1

export npm_config_cache="${CLAUSE_CACHE_DIR}/npm"
export PNPM_HOME="${CLAUSE_LOCAL}/pnpm"
export PNPM_STORE_DIR="${CLAUSE_CACHE_DIR}/pnpm-store"

# --- model runtime ----------------------------------------------------------
export OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11435}"
export OLLAMA_MODELS="${OLLAMA_MODELS:-${CLAUSE_MODELS_DIR}/ollama}"
export CLAUSE_OLLAMA_URL="${CLAUSE_OLLAMA_URL:-http://127.0.0.1:11435}"
export CLAUSE_LLAMACPP_URL="${CLAUSE_LLAMACPP_URL:-http://127.0.0.1:8080/v1}"
export CLAUSE_LLAMACPP_MODEL="${CLAUSE_LLAMACPP_MODEL:-${CLAUSE_MODELS_DIR}/gguf/qwen2.5-7b-instruct-q4_k_m.gguf}"

# --- application ------------------------------------------------------------
export CLAUSE_API_HOST="${CLAUSE_API_HOST:-127.0.0.1}"
export CLAUSE_API_PORT="${CLAUSE_API_PORT:-8000}"
export CLAUSE_WEB_PORT="${CLAUSE_WEB_PORT:-5173}"
export CLAUSE_LLM_TIMEOUT_S="${CLAUSE_LLM_TIMEOUT_S:-300}"

# --- containers (optional Tier 2) ------------------------------------------
export CLAUSE_CONTAINER_RUNTIME="${CLAUSE_CONTAINER_RUNTIME:-auto}"
export CLAUSE_CONTAINER_BIN="${CLAUSE_CONTAINER_BIN:-}"
export CLAUSE_VERSION="${CLAUSE_VERSION:-dev}"

# --- python ----------------------------------------------------------------
export PYTHONUNBUFFERED=1
export PYTHONDONTWRITEBYTECODE=1
export PIP_DISABLE_PIP_VERSION_CHECK=1

unset _p _clause_script_dir
