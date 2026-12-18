<div align="center">

# ⚖️ CLAUSE AI

### Local-first contract risk analysis — your documents stay on your machine

[![Release](https://img.badges.sh/badge?label=Release&message=2.0.3&color=145c49&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3ATag&logoColor=ffffff&logoSize=14)](./CHANGELOG.md)
[![Python](https://img.badges.sh/badge?label=Python&message=3.12%20%7C%203.13&color=1f5f99&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=python&logoColor=ffffff&logoSize=14)](https://www.python.org/)
[![FastAPI](https://img.badges.sh/badge?label=FastAPI&message=0.165.0&color=006b5f&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=fastapi&logoColor=ffffff&logoSize=14)](https://fastapi.tiangolo.com/)
[![Pydantic](https://img.badges.sh/badge?label=Pydantic&message=2.14.4&color=b01e4e&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=pydantic&logoColor=ffffff&logoSize=14)](https://docs.pydantic.dev/)
[![SQLAlchemy](https://img.badges.sh/badge?label=SQLAlchemy&message=2.1.10&color=a33a12&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=sqlalchemy&logoColor=ffffff&logoSize=14)](https://www.sqlalchemy.org/)
[![License: MIT](https://img.badges.sh/badge?label=License&message=MIT&color=2f855a&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3AScale&logoColor=ffffff&logoSize=14)](LICENSE)

[![React](https://img.badges.sh/badge?label=React&message=18.3.1&color=0b6a85&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=react&logoColor=ffffff&logoSize=14)](https://react.dev/)
[![TypeScript](https://img.badges.sh/badge?label=TypeScript&message=5.9.3&color=1d5fa8&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=typescript&logoColor=ffffff&logoSize=14)](https://www.typescriptlang.org/)
[![Vite](https://img.badges.sh/badge?label=Vite&message=7.3.8&color=4b4bd6&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=vite&logoColor=ffffff&logoSize=14)](https://vite.dev/)
[![Node](https://img.badges.sh/badge?label=Node&message=22&color=2f7a2f&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=nodedotjs&logoColor=ffffff&logoSize=14)](https://nodejs.org/)
[![Playwright](https://img.badges.sh/badge?label=Playwright&message=1.65.1&color=1f7a3a&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3APlay&logoColor=ffffff&logoSize=14)](https://playwright.dev/)

[![Runtime](https://img.badges.sh/badge?label=Runtime&message=Offline%20by%20default&color=a61b1b&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3ALock&logoColor=ffffff&logoSize=14)](#privacy)
[![Providers](https://img.badges.sh/badge?label=Providers&message=Local%20%2B%20BYOK&color=1e8449&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3ACloud&logoColor=ffffff&logoSize=14)](./docs/PROVIDERS.md)
[![Containers](https://img.badges.sh/badge?label=Containers&message=Docker%20%7C%20Kiri%20%7C%20Podman&color=1f66b5&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=docker&logoColor=ffffff&logoSize=14)](./docs/DEPLOYMENT.md)
[![UI](https://img.badges.sh/badge?label=UI&message=Chambers&color=8a5d1f&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3ALayoutDashboard&logoColor=ffffff&logoSize=14)](./docs/UX_REDESIGN.md)

[![Tests](https://img.badges.sh/badge?label=Tests&message=1167%20pytest%20%C2%B7%20135%20Vitest%20%C2%B7%2020%20e2e&color=2f6f4e&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3ABadgeCheck&logoColor=ffffff&logoSize=14)](./docs/VERIFICATION.md)
[![Auth](https://img.badges.sh/badge?label=Auth&message=Argon2%20%C2%B7%20CSRF%20%C2%B7%20RBAC&color=5b3fa8&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3AShieldCheck&logoColor=ffffff&logoSize=14)](./docs/AUTH.md)
[![Surfaces](https://img.badges.sh/badge?label=Surfaces&message=API%20%C2%B7%20CLI%20%C2%B7%20MCP%20%C2%B7%20Skill&color=8a5d1f&labelColor=11161d&labelTextColor=ffffff&messageTextColor=ffffff&style=flat&font=Space+Grotesk&fontWeight=600&logo=lucide%3ATerminal&logoColor=ffffff&logoSize=14)](./docs/SKILL.md)

<br/>

> **CLAUSE** turns a contract into a structured risk report: deterministic
> red-flag rules, a 0–100 weighted score, missing-protection detection, and
> optional reasoning from a **local** language model. It runs fully offline by
> default — no telemetry, no CDN, no account required on loopback. Online
> bring-your-own-key providers are opt-in, administrator-controlled, and
> require explicit per-provider consent, so no document leaves the machine
> unless you choose to send it.

</div>

---

## Screenshots

Captured from the local v2.0.3 stack with the Chambers interface
(light and dark, desktop and mobile).

| | |
|---|---|
| ![Library](./docs/screenshots/library.png) | ![Upload contract](./docs/screenshots/upload.png) |
| ![Analysis overview](./docs/screenshots/analysis-overview.png) | ![Findings](./docs/screenshots/findings.png) |
| ![Document viewer](./docs/screenshots/document-viewer.png) | ![Grounded chat](./docs/screenshots/chat-panel.png) |
| ![Compare versions](./docs/screenshots/compare.png) | ![Account and sessions](./docs/screenshots/account.png) |
| ![Provider settings](./docs/screenshots/providers.png) | ![Add BYOK provider dialog](./docs/screenshots/provider-dialog.png) |
| ![Sign in](./docs/screenshots/login.png) | ![Dark mode](./docs/screenshots/dark-mode.png) |
| ![Collapsible sidebar](./docs/screenshots/sidebar-collapsed.png) | ![Mobile library](./docs/screenshots/mobile.png) |

---

## Contents

- [Screenshots](#screenshots)
- [What's new](#whats-new)
- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [Hardware](#hardware)
- [Privacy](#privacy)
- [Providers and BYOK](#providers-and-byok)
- [Web workspace](#web-workspace)
- [Surfaces](#surfaces)
- [Security and verification](#security-and-verification)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [Disclaimer](#disclaimer)
- [License](#license)

---

## What's new

The v2.0.x line turns the local-first engine into a complete, hardened
application. Every change below is tracked in
[`IMPLEMENTATION_CHECKLIST.md`](./IMPLEMENTATION_CHECKLIST.md) and recorded
with live evidence in [`docs/VERIFICATION.md`](./docs/VERIFICATION.md).

| Area | What shipped |
|---|---|
| **Chambers UI redesign** | Every screen rebuilt in `web/`: warm parchment canvas, ink navigation rail, evergreen and brass accents, self-hosted IBM Plex Serif / Syne / DM Mono typography, inline SVG icons, animated score ring, risk gauge and radar, finding cards, paper-style document reader with minimap, grounded chat with citation chips, command palette, light/dark parity, responsive mobile layouts, and reduced-motion-safe CSS motion. axe clean (WCAG 2 A/AA) in light and dark. |
| **BYOK online providers** | Settings → Providers and `/api/v1/providers` support 23 provider presets: local Ollama and llama.cpp plus OpenAI, Azure OpenAI, Anthropic, Gemini, OpenRouter, Groq, Mistral, DeepSeek, xAI, Together, Fireworks, Perplexity, Cohere, Cerebras, Moonshot, Qwen, Zhipu, MiniMax, Nebius, SambaNova, and custom endpoints. Native Anthropic Messages and Gemini adapters, OpenAI-compatible adapter with custom auth header/API version, per-provider consent, encrypted key storage, task routing, live runtime refresh in API and worker, and automatic return to offline mode when the last online provider is removed. |
| **Collapsible sidebar and sign-out** | Desktop sidebar collapses to a persisted 78 px icon rail (preference stored in `localStorage`); mobile drawer stays unchanged. Signed-in sessions show an account card with a **Sign out** button in the sidebar and a **Sign out** command in the command palette; loopback installs with no account show no account chrome. |
| **Full account system** | First-run admin bootstrap, invite-only registration, username/email sign-in, Argon2id passwords, session cookies + CSRF, roles (admin / analyst / viewer), account page with profile, password change, recovery codes, sessions, API tokens with scopes, lockout and rate limits, audit trail, and loopback / local / lan access modes. |
| **Hardened Tier 2 containers** | One Compose stack for Docker, Kiri, and rootless Podman: non-root users, read-only root filesystems, internal-only `backend` network, loopback publishing, healthchecks, volume-backed data, backup/restore. Live-verified on Kiri 0.3.0; includes the writable `/app/.local/logs` mount fix and Kiri's `kiri build` + `up --no-build` path. |
| **Verified release** | `v2.0.3` tagged; full gate passes ruff, mypy, 1167 pytest, 135 Vitest, 20 Playwright, production web build, and offline scan of 60 allowed URLs. |

## What it does

| Capability | How it works |
|---|---|
| Parse PDF, DOCX, TXT, MD | Local parsers with page, size, archive, and timeout guards |
| Extract sections and clauses | Numbered-heading structure detection with exact offsets into the source |
| Find risk | Versioned YAML rule packs (`core`, `us-generic`, `us-ca`, `uk`, `eu`, `india`) |
| Score | Weighted 0–100 score with `LOW` / `MEDIUM` / `HIGH` / `CRITICAL` levels and dimension breakdown |
| Detect missing protections | Per-jurisdiction expectations (liability cap, governing law, termination, …) |
| Explain | Local model single-pass or map-reduce over the whole document, with coverage reporting |
| Ask grounded questions | Hybrid retrieval (FTS + embeddings, RRF fusion) with citations streamed over SSE and clickable document jumps |
| Compare versions | Clause, risk, score, and missing-protection diff between two analyses |
| Export | JSON, Markdown, PDF, and DOCX |
| Accounts and admin | Loopback/local/lan modes, bootstrap, invites, roles, sessions, CSRF, recovery codes, API tokens, audit |
| Local and BYOK models | Ollama, llama.cpp, mock, native Anthropic and Gemini, 19 OpenAI-compatible hosted presets (including Azure OpenAI and custom endpoint) |
| Web workspace | Library, upload flow, report overview, findings, document reader, grounded chat, compare, settings, account, onboarding, auth screens |
| Containers | Docker / Kiri / Podman compose stack, non-root, read-only rootfs, internal network, backup and restore |
| Automation | CLI, MCP server over stdio, portable agent skill, OpenAI/Anthropic tool schemas, Python/LangChain helpers |

Everything runs from one folder. There is no database server, queue service, or
vector database: SQLite, files, and a local model runtime are the whole stack.
Tier 2 containers are an optional OS-level isolation layer using the same data
directory and Compose file.

## Quick start

Requirements: Linux or macOS, Python 3.12 available or installable by the
bootstrap, ~8 GB RAM for the 3B model, ~10 GB free disk. Tier 1 needs no sudo
and no system-wide packages. Tier 2 additionally needs an OS-level container
runtime (Docker, Kiri, or Podman).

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

# 4. Web dependencies (once; the pnpm lockfile is authoritative)
(cd web && npm install --package-lock=false)

# 5. API + web
make dev

# 6. Background job worker (second terminal, or background it)
make worker

# Optional Tier 2: hardened containers (Docker, Kiri, or Podman)
make verify-containers && make up
# API  http://127.0.0.1:8000/api/v1/readyz
# Web  http://127.0.0.1:5173 (dev) or http://127.0.0.1:8080 (containers)
```

Tier 2 is live-verified on Kiri 0.3.0 (see
[`docs/VERIFICATION.md`](./docs/VERIFICATION.md) R11). Docker and Podman use
the same `deploy/compose.yaml` and scripts; their live runs are still recorded
as pending on this host. `make down` stops the stack without deleting `data/`.

`make onboard` is resumable and skippable:

```bash
./scripts/isolated/onboard.sh --offline --runtime none   # rules-only, no model
./scripts/isolated/onboard.sh --json           # machine-readable progress
```

First launch in the browser asks for an admin account (or you can skip
onboarding for a loopback-only rules session). Passwords are hashed with
Argon2id; sessions and CSRF follow the double-submit pattern. In `loopback`
mode the browser is trusted by default; switch to `local` or `lan` mode to
enforce sign-in for every request.

### First analysis

```bash
.venv/bin/clause analyze sample_docs/sample_nda.txt --rules-only
.venv/bin/clause analyze sample_docs/sample_nda.txt \
  --jurisdiction us-generic --depth deep --output report.json
.venv/bin/clause chat --report report.json "Which clauses should we negotiate first?"
.venv/bin/clause export --report report.json --format pdf
```

Or upload a file in the web app and watch the report fill in: overview,
findings, missing protections, document viewer, and grounded chat. The
**Settings → Providers** tab adds online BYOK providers or changes task
routing; see [Providers and BYOK](#providers-and-byok).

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
| Any (BYOK, opt-in) | hosted vendor model | vendor-dependent | Requires explicit online consent; text leaves the machine |

Embeddings use `nomic-embed-text` (~275 MB). Disk: models ~2–5 GB, app data
separate. Chat adds ~20–45 s per answer on the 7B CPU model. A local embedder
failure degrades indexing to lexical search without failing the analysis.

## Privacy

- **Local and offline by default.** Providers default to loopback
  Ollama/llama.cpp or an in-process mock, and offline mode blocks non-loopback
  endpoints in `SettingsLoader`. Online providers are opt-in, require explicit
  per-provider consent, and store keys encrypted at rest — see
  [`docs/PROVIDERS.md`](./docs/PROVIDERS.md).
- **No telemetry, analytics, or CDN.** Fonts are bundled `@fontsource` files,
  icons are inline SVG, and the UI loads only same-origin assets.
- **Documents stay in `data/`.** Blobs are content-addressed and can be
  encrypted at rest with AES-256-GCM (`storage.encrypt_at_rest`, `0600` key
  file; migrate with `clause encrypt-blobs`).
- **PII redaction is optional.** With `analysis.redact_pii`, emails, phones,
  SSNs, and account numbers are replaced by placeholders before the model sees
  them; the report restores the originals from an in-memory map.
- **Prompt-injection hygiene.** Contract text is treated as untrusted data;
  immutable rule packs drive deterministic findings, model output is structured
  and validated, chat answers must cite retrieved passages or are rewritten to
  “I could not find that in this document.”, and no tool execution is exposed
  to the model.
- **Offline proof.** `make offline-check` blocks sockets, requires a deliberate
  external connection to fail, then runs the engine with the blocker active.
  `scripts/isolated/offline_scan.sh` checks runtime URLs and only allows
  loopback, bootstrap hosts, and the approved BYOK preset catalogue (60 URLs).
- **Network use is limited to setup and explicit BYOK.** Downloading
  Python/Ollama and pulling a model once; then only providers an administrator
  explicitly enabled can leave the machine. `make onboard ARGS=--offline` skips
  the pull.

## Providers and BYOK

The default configuration in `config/models.yaml` points at loopback
providers only: Ollama (`127.0.0.1:11435`), llama.cpp server
(`127.0.0.1:8080/v1`), and the in-process `mock` provider (not a BYOK preset,
but shown in the configured providers list). Online providers are
stored in the existing `settings` table, never in committed config. The
`app.offline: true` default remains unchanged and the loader rejects any
enabled non-loopback provider while offline mode is on.

| Family | Presets | Wire protocol |
|---|---|---|
| Local runtimes | `ollama`, `llamacpp` | Ollama native, OpenAI-compatible |
| Native hosted APIs | `anthropic`, `gemini` | Anthropic Messages, Google Generative Language |
| OpenAI-compatible hosted | `openai`, `azure_openai`, `openrouter`, `groq`, `mistral`, `deepseek`, `xai`, `together`, `fireworks`, `perplexity`, `cohere`, `cerebras`, `moonshot`, `qwen`, `zhipu`, `minimax`, `nebius`, `sambanova`, `custom` | `/chat/completions` with optional custom auth header and `api-version` query |

Anthropic and Gemini have dedicated adapters for chat, streaming, structured
output, and model listing (Gemini also supports embeddings). Every other
hosted preset uses the shared OpenAI-compatible adapter; `custom` accepts any
OpenAI-compatible endpoint. Anthropic does not support embeddings and is
rejected for the embeddings task.

Safety and control:

- **Explicit consent.** Adding an online provider requires `allow_online: true`
  and a confirmed consent checkbox in the UI. The API replies `409` with
  `ONLINE_CONSENT_REQUIRED` otherwise, then switches the persisted app override
  to `offline: false` for future analyses.
- **Encrypted keys.** API keys are sealed with AES-256-GCM; the key file is
  `data/keys/provider.key` with mode `0600`. Responses expose only
  `has_api_key` and a masked last-four hint; blank updates preserve the key and
  `clear_api_key` removes it. Keys are never logged or returned.
- **Offline guardrails.** Provider probes are blocked in offline mode; deleting
  the last active online provider automatically restores offline mode; the
  provider panel also offers **Restore offline mode** when no online provider is
  active.
- **Admin and CSRF.** Provider mutations require the admin-or-loopback guard
  and CSRF; built-in config providers cannot be deleted and routed providers
  cannot be removed while still in use.
- **No restart needed.** Saving providers or routing refreshes the API router
  immediately; the background worker re-reads persisted configuration at the
  start of each job and rebuilds its router when the config signature changes.
- **Task routing.** Choose provider and model per task: analysis, section
  reasoning, chat, and embeddings. Model ids remain free text so new vendor ids
  work without upgrading.

API surface: `GET/POST /api/v1/providers`, `PUT/DELETE
/api/v1/providers/{id}`, `PUT /api/v1/providers/routing`, `POST
/api/v1/providers/{id}/test`, `POST /api/v1/providers/offline`, and `GET
/api/v1/health/providers`. Full details are in
[`docs/PROVIDERS.md`](./docs/PROVIDERS.md).

## Web workspace

The **Chambers** interface is a complete React 18 + TypeScript application
with no remote assets and no runtime dependency on a CDN.

| Surface | What it includes |
|---|---|
| **Shell** | Dark grouped navigation rail, workspace privacy footer, command palette (`Ctrl K`), engine-ready status pill, theme toggle with persisted light/dark preference, skip link, responsive mobile drawer, and collapsible desktop sidebar (icon rail persisted in `localStorage`). |
| **Library** | Workspace KPI strip (analyses, completed, elevated risk, documents), search and status filters, risk meter, delete confirmation, and card reflow on mobile. |
| **Upload** | Three-step Select → Configure → Analyze flow, drag-and-drop dropzone, depth/jurisdiction options, recent documents, staged progress polling, and privacy assurance. |
| **Analysis report** | Sticky header with animated score medallion, severity strip, tabbed Overview (risk gauge, dimension radar, missing protections, AI narrative, coverage), Findings (filter and disclosure cards with evidence), Document (paper-style reader, clause outline, minimap, risk and search highlighting), and Chat (streamed grounded answers, clickable citation chips that locate text, token usage, copy/regenerate). |
| **Compare** | Before/after scoreboard, analysis picker, and grouped new/resolved/changed risk cards with severity bars. |
| **Settings** | Engine, **Providers** (banner, configured cards, add/edit dialog with consent, test results, task routing), Defaults, Rules, Data, and Appearance panels. |
| **Account** | Identity header, profile, password change, recovery codes, active sessions, API tokens with scopes, and danger zone. |
| **Auth and onboarding** | Split editorial sign-in / register / forgot / reset screens with password strength meter, first-run admin bootstrap, and the setup wizard with progress rail. |
| **Sessions** | Signed-in sidebar account card with **Sign out** button, command-palette **Sign out** command, and login/session handling across reloads. |

Routing: `/library`, `/upload`, `/analysis/:id/:tab`, `/compare`, `/settings`,
`/account`, `/onboarding`, `/first-run`, `/login`, `/register`,
`/forgot-password`, `/reset-password`, `/dev/ui` (design-system catalogue), and
an in-app 404. Motion is CSS-only and disabled under
`prefers-reduced-motion: reduce`; focus rings, labels, roles, and contrast are
verified with axe in both themes.

## Surfaces

### API

FastAPI under `/api/v1` (`auth`, `users`, `documents`, `analyses`, `chat`,
`exports`, `jobs`, `settings`, `providers`, `rules`, `audit`, `health`,
`onboarding`, `data`, plus WebSocket and `readyz`/`healthz` probes). OpenAPI is
served at `/api/v1/openapi.json` when the API runs. Auth: cookie session + CSRF
header, or a scoped bearer token (`read`/`write`/`export`/`chat`/`admin`).
Start with `clause serve` or `make api`.

### CLI

`.venv/bin/clause` provides `analyze`, `extract`, `chat`, `compare`, `export`,
`eval`, `models`, `doctor`, `status`, `serve`, `encrypt-blobs`, and `version`.
Every command supports `--json` and prints a `{ok, data}` or `{ok: false, error}`
envelope. See [`docs/CLI.md`](./docs/CLI.md).

### MCP

`clauseai-mcp --root .` speaks MCP over stdio and exposes the same eight tools
as the universal schemas (`health`, `analyze`, `extract`, `list`, `get`, `ask`,
`compare`, `export`) plus resources and prompts. See
[`docs/MCP.md`](./docs/MCP.md).

### Agent skill

[`skill/clause-ai/SKILL.md`](./skill/clause-ai/SKILL.md) is portable: drop the
folder into any agent's skills directory, or call the wrapper directly:

```bash
python skill/clause-ai/scripts/clause_cli.py analyze contract.pdf --json
```

The wrapper prefers the local API, falls back after an 8-second queued stall,
and can run the engine in-process. Tool schemas and prompt packs for other
hosts live in [`docs/tools/`](./docs/tools/).

## Security and verification

- **Accounts:** Argon2id (`time_cost=3`, 64 MiB, `parallelism=2`) with
  optional pepper, password history, zxcvbn-style strength policy, lockout and
  rate limits, generic login errors, hashed invite and recovery codes, hashed
  scoped API tokens, session revocation on disable/delete, and audit events.
- **Request safety:** double-submit CSRF on mutating browser requests,
  same-origin checks, Host allowlist and TLS enforcement in `lan` mode,
  scoped bearer tokens, admin guards, upload type/size/archive/timeout limits,
  and safe path resolution under the project root.
- **Containers:** non-root UID, read-only root filesystem, internal-only
  `backend` network with loopback-published API/web ports, no Docker socket
  mount, and data retained under `data/`. Kiri 0.3.0 live run verified API and
  worker egress fail with `Network is unreachable`, container backup schema
  `0002`, and clean teardown.
- **Verification:** `./scripts/verify.sh --full` passes ruff, mypy (103 source
  files), 1167 pytest tests, 135 Vitest tests in 23 files, 20 Playwright e2e
  tests, production web build, and the offline scan. Browser checks run axe
  (WCAG 2 A/AA) at light and dark with zero violations; live provider and
  analysis flows were exercised against the local stack.
- **Honest gaps:** Docker and Podman live container runs are unrecorded on
  this host (same Compose file; Kiri live verified), historical milestone tags
  were not invented retroactively, and optional P1 items (reranker, OCR /
  encrypted-PDF decryption) are not in the current checklist. Details and
  commands are in [`docs/VERIFICATION.md`](./docs/VERIFICATION.md).

## Troubleshooting

| Symptom | Action |
|---|---|
| `make doctor` says no provider | `make provider`; then `make doctor` |
| Model pull fails or is slow | Check disk (≈5 GB), rerun `make onboard`; rules-only still works |
| Port 8000/5173 in use | `make stop`, or set `CLAUSE_API_PORT` / `CLAUSE_WEB_PORT` |
| Login loop after first run | Clear site cookies; ensure API and web host match; in `local`/`lan` mode sign in |
| Online provider rejected with consent error | Enable online consent in the Add/Edit dialog or send `allow_online: true`; offline mode blocks online providers by design |
| Provider tests fail in offline mode | Switch off offline mode only for approved providers; loopback providers need their local server running |
| `readyz` not green | `make doctor`, then inspect `.local/logs/api.log` |
| Upload stays queued | Run the background worker (`make worker`), or start the stack with `make up`; check `make status` |
| Forgot password / locked out | Use a recovery code from Account → Security, or reset with an admin; lockout window clears automatically |
| Sign out control missing | Loopback installs without a signed-in account intentionally show no account chrome; use `local`/`lan` mode for accounts |
| Sidebar stays collapsed / expanded | Click the rail toggle; preference is stored in `localStorage` key `clauseai:sidebar-collapsed` |
| Web build fails | `(cd web && npm install --package-lock=false)` then `npm --prefix web run build`; keep the `pnpm-lock.yaml` lockfile authoritative |
| `make offline-check` fails after adding a provider | The runtime URL must be loopback, a bootstrap host, or an approved BYOK preset; see [`docs/PROVIDERS.md`](./docs/PROVIDERS.md) |
| Container stack issues | `make container-doctor`; read-only rootfs logs go to the mounted `data/logs`; Kiri uses `kiri build` plus `up --no-build` |
| MCP reports an unmigrated database | `.venv/bin/alembic -c engine/alembic.ini upgrade head` |
| Slow CPU analysis | Use `--depth fast`, the 3B model, or rules-only |

Diagnostics: `make doctor`, `.venv/bin/clause doctor --json --strict`,
`make status`, and `.local/logs/`. Full checks: `make verify` (fast) and
`make verify-full`.

## Documentation

| Document | Contents |
|---|---|
| [`docs/ISOLATED_SETUP.md`](./docs/ISOLATED_SETUP.md) | Project-local toolchain and isolation |
| [`docs/ONBOARDING.md`](./docs/ONBOARDING.md) | Web and CLI first-run flows |
| [`docs/AUTH.md`](./docs/AUTH.md) | Accounts, sessions, CSRF, tokens, recovery, roles |
| [`docs/PROVIDERS.md`](./docs/PROVIDERS.md) | Local and BYOK provider catalogue, security, API, UI |
| [`docs/UX_REDESIGN.md`](./docs/UX_REDESIGN.md) | Chambers design system, page-by-page rebuild, verification |
| [`docs/CLI.md`](./docs/CLI.md) | Every command with examples |
| [`docs/MCP.md`](./docs/MCP.md) | MCP tools, resources, prompts, client config |
| [`docs/SKILL.md`](./docs/SKILL.md) | Portable agent skill and wrapper |
| [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) | Containers, systemd units, topology, runtime matrix |
| [`docs/CONTAINERS.md`](./docs/CONTAINERS.md) | Compose stack and hardening |
| [`docs/PERFORMANCE.md`](./docs/PERFORMANCE.md) | Measured latency and memory |
| [`docs/EVALUATION.md`](./docs/EVALUATION.md) | Annotated dataset, metrics, model comparison |
| [`docs/THIRD_PARTY.md`](./docs/THIRD_PARTY.md) | Licence inventory and audit results |
| [`docs/VERIFICATION.md`](./docs/VERIFICATION.md) | What was measured, live evidence, and gaps |
| [`docs/DECISIONS.md`](./docs/DECISIONS.md) | Architecture decision records |
| [`docs/EXECUTION_PROTOCOL.md`](./docs/EXECUTION_PROTOCOL.md) | Resume protocol, state file, invariants |
| [`docs/IMPLEMENTATION_PLAN.md`](./docs/IMPLEMENTATION_PLAN.md) | Code-level design and schemas |
| [`IMPLEMENTATION_CHECKLIST.md`](./IMPLEMENTATION_CHECKLIST.md) | Build order and live progress |
| [`CHANGELOG.md`](./CHANGELOG.md) | Release notes v2.0.0–v2.0.3 and unreleased work |

Maintainers: `make test`, `make lint`, `make verify-full`, `make audit`,
`make bench`, `make offline-check`, `make verify-containers`.

## Disclaimer

CLAUSE AI is a document-analysis tool, not a lawyer and not legal advice. Rule
packs and model output can be wrong, incomplete, or out of date for your
jurisdiction. Review every finding against the original contract and consult a
qualified professional before signing anything. Online providers, when
enabled, send contract text to the selected vendor under that vendor's terms;
verify their data handling before enabling them. The software is provided
under the MIT License, without warranty of any kind.

## License

MIT — see [`LICENSE`](./LICENSE).
