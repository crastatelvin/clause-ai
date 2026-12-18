<div align="center">

# ⚖️ CLAUSE AI

### Local-first contract risk analysis — your documents never leave the machine

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev/)
[![Local models](https://img.shields.io/badge/LLM-Ollama_%7C_llama.cpp-1e8449?style=for-the-badge)](https://ollama.com/)
[![Offline](https://img.shields.io/badge/Runtime-Offline-c0392b?style=for-the-badge)](#-privacy)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=for-the-badge)](LICENSE)

<br/>

> **CLAUSE** turns a contract into a structured risk report: deterministic
> red-flag rules, a 0–100 weighted score, missing-protection detection, and
> optional reasoning from a **local** language model. No cloud API, no API key,
> no telemetry, and no document ever leaves the machine.

</div>

---

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [Hardware](#hardware)
- [Privacy](#privacy)
- [Surfaces](#surfaces)
- [Screenshots](#screenshots)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [Disclaimer](#disclaimer)
- [License](#license)

---

## What it does

| Capability | How it works |
|---|---|
| Parse PDF, DOCX, TXT, MD | Local parsers with page, size, archive, and timeout limits |
| Extract sections and clauses | Numbered-heading structure detection with offsets into the source |
| Find risk | Versioned YAML rule packs (`core`, `us-generic`, `us-ca`, `uk`, `eu`, `india`) |
| Score | Weighted 0–100 score with levels `LOW`/`MEDIUM`/`HIGH`/`CRITICAL` |
| Detect missing protections | Per-jurisdiction expectations (liability cap, governing law, …) |
| Explain | Local model single-pass or map-reduce over the whole document |
| Ask grounded questions | Hybrid retrieval (FTS + embeddings) with citations, streamed over SSE |
| Compare versions | Clause, risk, score, and missing-protection diff between two reports |
| Export | JSON, Markdown, PDF, and DOCX |
| Accounts | Username/password, sessions, CSRF, API tokens with scopes, invites |
| Automation | CLI, MCP server, portable agent skill, OpenAI/Anthropic tool schemas |

Everything runs from one folder. There is no database server, queue service, or
vector database: SQLite, files, and a local model runtime are the whole stack.

## Quick start

Requirements: Linux or macOS, Python 3.12 available or installable by the
bootstrap, ~8 GB RAM for the 3B model, ~10 GB free disk. No sudo and no
system-wide packages.

```bash
git clone https://github.com/crastatelvin/clause-ai.git
cd clause-ai

# 1. Toolchain (portable uv, Python 3.12, .venv, deps) — project-local
./scripts/isolated/bootstrap_tools.sh

# 2. Local model runtime (portable Ollama on 127.0.0.1:11435)
./scripts/isolated/install_ollama.sh
make provider

# 3. Guided setup: detects hardware, pulls one model, runs a smoke test
make onboard

# 4. Web dependencies (once; keeps the pnpm lockfile authoritative)
(cd web && npm install --package-lock=false)

# 5. API + web
make dev

# Optional Tier 2: harden with containers (Docker, Podman, or Kiri)
make verify-containers && make up
# API  http://127.0.0.1:8000/api/v1/readyz
# Web  http://127.0.0.1:5173
```

`make onboard` is resumable and skippable:

```bash
./scripts/isolated/onboard.sh --offline --runtime none   # rules-only, no model
./scripts/isolated/onboard.sh --json           # machine-readable progress
```

First launch in the browser asks for an admin account (or you can skip
onboarding for a loopback-only rules session). Passwords are hashed with
Argon2; sessions and CSRF follow the double-submit pattern.

### First analysis

```bash
.venv/bin/clause analyze sample_docs/sample_nda.txt --rules-only
.venv/bin/clause analyze sample_docs/sample_nda.txt \
  --jurisdiction us-generic --depth deep --output report.json
.venv/bin/clause chat --report report.json "Which clauses should we negotiate first?"
.venv/bin/clause export --report report.json --format pdf
```

Or upload a file in the web app and watch the report fill in: overview,
findings, missing protections, document viewer, and chat.

## Hardware

The rules engine is instant on any machine. Model choice decides latency and
quality; the 7B CPU numbers below are measured on a 6-core laptop with 24 GB
RAM (see [`docs/PERFORMANCE.md`](./docs/PERFORMANCE.md)).

| Machine | Suggested model | Analysis latency (CPU) | Notes |
|---|---|---|---|
| 8 GB RAM, 4 cores | `qwen2.5:3b-instruct-q4_K_M` | ~30–60 s | Good summaries, lighter reasoning |
| 16 GB RAM, 6–8 cores | `qwen2.5:7b-instruct-q4_K_M` | ~90–190 s | Default; best CPU quality |
| 32 GB RAM + GPU 8 GB+ | 7B–14B via Ollama/llama.cpp | seconds | Ollama offloads layers automatically |
| Any (no model) | rules only | < 0.1 s | Deterministic report, no LLM section |

Embeddings use `nomic-embed-text` (~275 MB). Disk: models ~2–5 GB, app data
separate. Chat adds ~20–45 s per answer on the 7B CPU model.

## Privacy

- **Local and offline by default.** Providers default to loopback
  Ollama/llama.cpp or an in-process mock, and offline mode blocks non-loopback
  endpoints. Optional bring-your-own-key online providers (OpenAI, Anthropic,
  Gemini, OpenRouter, and more) are administrator-configured, require explicit
  online consent per provider, and store keys encrypted at rest — see
  [`docs/PROVIDERS.md`](docs/PROVIDERS.md). `scripts/isolated/offline_scan.sh`
  still fails on non-loopback URLs outside the approved preset catalogue.
- **No telemetry, analytics, or CDN.** Fonts are bundled `@fontsource` files;
  the UI loads only same-origin assets.
- **Documents stay in `data/`.** Blobs are content-addressed and can be
  encrypted at rest with AES-256-GCM (`storage.encrypt_at_rest`, `0600` key
  file; migrate with `clause encrypt-blobs`).
- **PII redaction is optional.** With `analysis.redact_pii`, emails, phones,
  SSNs, and account numbers are replaced by placeholders before the model sees
  them; the report restores the originals from an in-memory map.
- **Offline proof.** `make offline-check` blocks sockets, requires a deliberate
  external connection to fail, then runs the engine with the blocker active.
- **Network use is limited to setup:** downloading Python/Ollama and pulling a
  model once. `make onboard ARGS=--offline` skips the pull.

## Surfaces

### API

FastAPI under `/api/v1` (`auth`, `documents`, `analyses`, `chat`, `jobs`,
`settings`, `rules`, `audit`, `users`, `data`, `readyz`). OpenAPI is served at
`/api/v1/openapi.json` when the API runs. Auth: cookie session + CSRF header,
or a scoped bearer token (`read`/`write`/`admin`). Start with
`clause serve` or `make api`.

### CLI

`.venv/bin/clause` provides `analyze`, `extract`, `chat`, `compare`, `export`,
`eval`, `models`, `doctor`, `status`, `serve`, `encrypt-blobs`, `version`.
Every command supports `--json` and prints a `{ok, data}` or
`{ok: false, error}` envelope. See [`docs/CLI.md`](./docs/CLI.md).

### MCP

`clauseai-mcp --root .` speaks MCP over stdio and exposes the same eight tools
as the universal schemas (`health`, `analyze`, `extract`, `list`, `get`, `ask`,
`compare`, `export`) plus resources and prompts. See
[`docs/MCP.md`](./docs/MCP.md).

### Agent skill

[`skill/clause-ai/`](./skill/clause-ai/SKILL.md) is portable: drop the folder
into any agent's skills directory, or call the wrapper directly:

```bash
python skill/clause-ai/scripts/clause_cli.py analyze contract.pdf --json
```

The wrapper uses the local API first and falls back to the engine in-process.
Tool schemas for other hosts live in [`docs/tools/`](./docs/tools/).

## Screenshots

| | |
|---|---|
| ![Upload](./docs/screenshots/upload.png) | ![Dashboard](./docs/screenshots/dashboard.png) |
| ![Findings](./docs/screenshots/risks-ai.png) | ![Document viewer](./docs/screenshots/document-viewer.png) |
| ![Chat](./docs/screenshots/chat-panel.png) | ![Comparison heatmap](./docs/screenshots/heatmap-comparison.png) |
| ![PDF export](./docs/screenshots/pdf-export.png) | ![Dark mode](./docs/screenshots/dark-mode.png) |

## Troubleshooting

| Symptom | Action |
|---|---|
| `make doctor` says no provider | `make provider`; then `make doctor` |
| Model pull fails or is slow | Check disk (≈5 GB), rerun `make onboard`; rules-only still works |
| Port 8000/5173 in use | `make stop`, or set `CLAUSE_API_PORT`/`CLAUSE_WEB_PORT` |
| Login loop after first run | Clear the site cookies; ensure the API and web host match |
| `readyz` not green | `make doctor`, then inspect `.local/logs/api.log` |
| Locked out | Wait for the lockout window, or reset with a recovery code from Account → Security |
| Web build fails | `(cd web && npm install --package-lock=false)` then `npm --prefix web run build` |
| MCP reports an unmigrated database | `.venv/bin/alembic -c engine/alembic.ini upgrade head` |
| Slow CPU analysis | Use `--depth fast`, the 3B model, or rules-only |

Diagnostics: `make doctor`, `.venv/bin/clause doctor --json --strict`, `make status`,
and `.local/logs/`. Full checks: `make verify` (fast) and `make verify-full`.

## Documentation

| Document | Contents |
|---|---|
| [`docs/ISOLATED_SETUP.md`](./docs/ISOLATED_SETUP.md) | Project-local toolchain and isolation |
| [`docs/ONBOARDING.md`](./docs/ONBOARDING.md) | Web and CLI first-run flows |
| [`docs/AUTH.md`](./docs/AUTH.md) | Accounts, sessions, CSRF, tokens, recovery |
| [`docs/CLI.md`](./docs/CLI.md) | Every command with examples |
| [`docs/MCP.md`](./docs/MCP.md) | MCP tools, resources, prompts, client config |
| [`docs/SKILL.md`](./docs/SKILL.md) | Portable agent skill and wrapper |
| [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) | Containers, systemd units, topology |
| [`docs/CONTAINERS.md`](./docs/CONTAINERS.md) | Compose stack and hardening |
| [`docs/PERFORMANCE.md`](./docs/PERFORMANCE.md) | Measured latency and memory |
| [`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md) | Licence inventory and audit results |
| [`docs/VERIFICATION.md`](./docs/VERIFICATION.md) | What was measured, and gaps |
| [`docs/DECISIONS.md`](./docs/DECISIONS.md) | Architecture decision records |
| [`IMPLEMENTATION_CHECKLIST.md`](./IMPLEMENTATION_CHECKLIST.md) | Build order and live progress |

Maintainers: `make test`, `make lint`, `make verify-full`, `make audit`,
`make bench`, `make offline-check`, `make verify-containers`.

## Disclaimer

CLAUSE AI is a document-analysis tool, not a lawyer and not legal advice. Rule
packs and model output can be wrong, incomplete, or out of date for your
jurisdiction. Review every finding against the original contract and consult a
qualified professional before signing anything. The software is provided under
the MIT License, without warranty of any kind.

## License

MIT — see [`LICENSE`](./LICENSE).
