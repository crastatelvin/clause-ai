# Onboarding — CLI and Web

> Goal: a first-time user (or a fresh machine) goes from clone to a working,
> fully local analysis in one guided flow, without reading the README and without
> installing anything system-wide.

Onboarding exists twice, over the same state and the same backend:

1. **CLI onboarding** — `./scripts/isolated/onboard.sh`, for bootstrap/setup.
2. **Web onboarding** — `/onboarding`, for first-run in the browser.

Both are idempotent, resumable, and skippable. Neither requires a cloud account.

---

## 1. Shared state

`data/onboarding.json` is the single source of truth:

```json
{
  "schema_version": 1,
  "status": "in_progress",
  "started_at": "2026-12-03T10:00:00Z",
  "completed_at": null,
  "environment": {
    "os": "linux",
    "arch": "x86_64",
    "ram_gb": 23,
    "cpu_cores": 6,
    "gpu": null,
    "disk_free_gb": 180
  },
  "isolation": {
    "root": "/home/devi/Projects/clause-ai",
    "data_dir": "/home/devi/Projects/clause-ai/data",
    "models_dir": "/home/devi/Projects/clause-ai/.local/models"
  },
  "toolchain": {
    "python": "3.12.x",
    "venv": ".venv",
    "node": "26.x",
    "package_manager": "pnpm"
  },
  "runtime": {
    "kind": "ollama",
    "base_url": "http://127.0.0.1:11435",
    "version": "x.y.z",
    "managed_by_clauseai": true
  },
  "models": {
    "analysis": "qwen2.5:7b-instruct-q4_K_M",
    "fast": "qwen2.5:3b-instruct-q4_K_M",
    "embeddings": "nomic-embed-text"
  },
  "defaults": {
    "depth": "balanced",
    "jurisdiction": "generic",
    "language": "en"
  },
  "access": {
    "mode": "loopback",
    "auth_required": false,
    "registration_policy": "invite",
    "admin_created": false,
    "tls": false,
    "allowed_hosts": ["127.0.0.1", "localhost"]
  },
  "checks": {
    "provider_health": true,
    "models_present": true,
    "smoke_rules": true,
    "smoke_llm": true,
    "database": true
  },
  "steps_completed": ["environment", "isolation", "toolchain", "runtime",
                       "models", "defaults", "access", "smoke"],
  "notes": []
}
```

Rules:

- `status`: `not_started | in_progress | completed | skipped`.
- Web onboarding reads and writes this through the API, not directly.
- CLI writes it atomically (`tmp` + rename).
- Deleting the file resets onboarding; the Settings page has a “Run setup
  again” action that sets `status = in_progress` and preserves choices.
- If the app starts and `status != completed`, the web UI redirects to
  `/onboarding` unless `CLAUSE_SKIP_ONBOARDING=1`.

---

## 2. CLI onboarding

### 2.1 Invocation

```bash
./scripts/isolated/onboard.sh
```

Non-interactive:

```bash
./scripts/isolated/onboard.sh \
  --yes \
  --runtime ollama \
  --profile cpu-balanced \
  --depth balanced \
  --jurisdiction generic \
  --access loopback \
  --skip-llm-smoke
```

Flags:

| Flag | Values | Default |
|---|---|---|
| `--yes` | – | off (interactive) |
| `--runtime` | `ollama`, `llamacpp`, `external`, `none` | detected / `ollama` |
| `--profile` | `cpu-fast`, `cpu-balanced`, `cpu-quality`, `custom` | `cpu-balanced` |
| `--model` | any provider model id | from profile |
| `--embed-model` | any embedding model id | `nomic-embed-text` |
| `--depth` | `fast`, `balanced`, `deep` | `balanced` |
| `--jurisdiction` | `generic`, `us-generic`, `us-ca`, `uk`, `eu`, `india` | `generic` |
| `--access` | `loopback`, `local`, `lan` | `loopback` |
| `--auth` | `on`, `off` | `off` for loopback, `on` for local/lan |
| `--registration` | `bootstrap`, `invite`, `open`, `closed` | `invite` |
| `--admin-user` | username | prompted when auth is on |
| `--admin-email` | email | optional |
| `--skip-web` | – | install web deps? |
| `--skip-llm-smoke` | – | run rules-only smoke only |
| `--force` | – | overwrite config/state |
| `--dry-run` | – | print actions only |

Exit codes: `0` success, `2` invalid flag, `3` environment failure, `4` runtime
failure, `5` model download failure, `6` smoke test failure.

### 2.2 Step-by-step UX

```
CLAUSE AI — LOCAL SETUP
No system-wide installs. Everything stays in this folder.

[1/10] Environment
  OS .............. Linux x86_64
  CPU ............. 6 cores
  RAM ............. 23 GB
  GPU ............. none detected
  Disk free ....... 180 GB
  Recommended ..... CPU-balanced (7B)

[2/10] Isolation
  Project root .... /home/devi/Projects/clause-ai
  Toolchain ....... .local/
  Data ............ data/
  Models .......... .local/models/
  [ok] no sudo, no global installs

[3/10] Toolchain
  uv .............. .local/bin/uv (pinned)
  Python .......... .venv/bin/python (3.12.x)
  Node ............ system node 26.x (no install)
  Web deps ........ web/node_modules

[4/10] Runtime
  1) Ollama portable (recommended)
  2) llama.cpp portable
  3) Existing OpenAI-compatible server
  4) Rules-only (no model)
  Choose [1]:

[5/10] Hardware profile
  1) Fast      3B   ~2 GB   quick, lower quality
  2) Balanced  7B   ~5 GB   recommended for 16+ GB RAM
  3) Quality   14B  ~9 GB   slower on CPU
  Choose [2]:

[6/10] Models
  [x] qwen2.5:7b-instruct-q4_K_M
  [x] qwen2.5:3b-instruct-q4_K_M   (fast sections)
  [x] nomic-embed-text              (retrieval)
  Download now? [Y/n]

[7/10] Defaults
  Analysis depth .... balanced
  Jurisdiction ...... generic
  Language .......... English
  Accept? [Y/n]

[8/10] Access & accounts
  1) Loopback only, no login (recommended for one user)
  2) Loopback + login (accounts on this machine)
  3) LAN + login + TLS (trusted network)
  Choose [1]:

  # if 2 or 3:
  Create the first admin
    Username ........ devi
    Display name .... Devi
    Email (optional) .
    Password ........ **************   (12+ chars, strength: strong)
    Confirm ......... **************
  Registration policy [invite]:
  Recovery codes will be shown once after creation.

[9/10] Smoke test
  [ok] database created
  [ok] rules-only analysis (sample_nda.txt) 0.04s
  [ok] provider health
  [ok] LLM analysis 12.8s
  [ok] report schema valid

[10/10] Done
  Start:  make dev
  API:    http://127.0.0.1:8000
  Web:    http://127.0.0.1:5173
  Data:   ./data
  Stop:   make stop
  Re-run: ./scripts/isolated/onboard.sh
```

### 2.3 Edge cases

| Case | Behavior |
|---|---|
| Run as root | Abort: “Run as your normal user; no sudo.” |
| Existing `.env.local` | Ask to keep/replace; `--force` replaces |
| Port in use | Offer next free port; write it to config |
| Low disk (< required + 2 GB) | Warn; allow rules-only |
| Unsupported arch | Offer rules-only or external runtime |
| Ollama download fails | Offer llama.cpp; if that fails, rules-only |
| Model download interrupted | Resume/retry; record partial state |
| Provider starts but model missing | Pull selected model; allow skip |
| LLM smoke exceeds timeout | Mark `smoke_llm=false`; app still works |
| User chooses LAN | Require admin account + TLS (or trusted proxy) before enabling |
| Auth enabled, weak password | Reject with the policy checklist; re-prompt |
| Username already exists | Reject; offer login or a different name |
| Zero users and login mode | Print bootstrap token and the `/first-run` URL |
| Recovery codes shown | Require “I saved these codes” before continuing |
| Container mode selected | Install runtime only after explicit confirmation |
| Non-interactive mode | Fail fast with actionable exit code; never prompt |

### 2.4 CLI implementation

- `scripts/isolated/onboard.sh` — thin bash orchestrator, sources `env.sh`,
  calls Python `clauseai.cli onboard` for logic. Bash only handles detection and
  prompts if Python is not yet installed; after toolchain, Python takes over.
- `engine/clauseai/cli.py` — `onboard` command with `--non-interactive` and JSON
  output for automation.
- All actions are idempotent and recorded in `onboarding.json`.
- A `--dry-run` prints the exact commands without executing them.

---

## 3. Web onboarding

### 3.1 Flow

Route: `/onboarding`. Full-screen layout (no sidebar) with a stepper.

| Step | Screen | Actions |
|---|---|---|
| 1 | **Welcome** | “100% local. Your contracts never leave this machine.” Start / Skip |
| 2 | **Environment** | Show detected OS/CPU/RAM/GPU/disk; provider status; “Retry” |
| 3 | **Runtime** | Execution: project-local or containers (Docker / Kiri / Podman); then Ollama / llama.cpp / external / rules-only; start command; test connection |
| 4 | **Model** | Installed models, recommended for hardware, size/license, Pull button with progress |
| 5 | **Defaults** | Depth, jurisdiction, language; explain each |
| 6 | **Access & account** | Loopback no-login / loopback + login / LAN + TLS; create the first admin (username, display name, optional email, password + strength, confirm); registration policy; recovery codes shown once |
| 7 | **Smoke test** | Run sample NDA; show a mini report; rules + LLM results |
| 8 | **Done** | Summary, start analyzing, link to sample/library |

A user can go back; choices persist per step. “Skip” is allowed only for model
steps and lands in rules-only mode with a visible badge.

### 3.2 Backend API

All routes under `/api/v1/onboarding` and `/api/v1`.

| Method | Route | Purpose |
|---|---|---|
| GET | `/onboarding/status` | `{status, steps, state}` |
| POST | `/onboarding/detect` | hardware + provider detection |
| POST | `/onboarding/step` | persist one step’s choices |
| POST | `/onboarding/complete` | validate + mark complete |
| POST | `/onboarding/reset` | reset to `in_progress` |
| GET | `/providers/health` | provider reachable + version |
| GET | `/models` | installed + recommended + sizes |
| POST | `/models/pull` | start pull job; SSE progress |
| POST | `/onboarding/smoke-test` | run sample analysis, return report summary |
| GET | `/auth/bootstrap-status` | whether first-admin creation is required |
| POST | `/auth/register` | first admin (bootstrap token) or invite registration |
| POST | `/auth/login` | post-onboarding sign in (local/lan) |

Example `GET /onboarding/status`:

```json
{
  "status": "in_progress",
  "steps": [
    {"id": "environment", "label": "Environment", "complete": true},
    {"id": "runtime", "label": "Runtime", "complete": false}
  ],
  "state": { "...": "..." }
}
```

Example `POST /models/pull`:

```json
{ "provider": "ollama", "model": "qwen2.5:7b-instruct-q4_K_M" }
```

Response `202`:

```json
{ "job_id": "job_...", "events_url": "/api/v1/jobs/job_.../events" }
```

### 3.3 UI requirements

- No external assets. Local fonts only.
- Progress is visible and cancellable.
- Errors are actionable: show the exact local command, not a generic failure.
- “Test connection” has a 5s timeout and a clear success/failure state.
- Pull progress shows bytes, percent, and ETA when available.
- The rules-only path is always one click away.
- Accessibility: stepper is keyboard-navigable; focus moves to the step heading;
  errors announced via `aria-live`.
- Mobile: single column, sticky footer actions.

### 3.4 First-run behavior

- `GET /api/v1/health` includes `onboarding_complete` and `users_exist`.
- Routing on load:
  - `users == 0` and auth intended → `/first-run` (bootstrap admin).
  - onboarding incomplete → `/onboarding` (unless `CLAUSE_SKIP_ONBOARDING=1`).
  - complete + authenticated → `/library`.
  - complete + not authenticated (local/lan) → `/login`.
- Settings has “Re-run onboarding” and “Reset onboarding”.
- The API never blocks analysis solely because onboarding is incomplete; the UI
  guides, it does not gate. The one exception is `lan` mode, which refuses to
  start without an admin and TLS.
- Recovery codes are shown exactly once at admin creation, with a download
  button and a required acknowledgement checkbox.

---

## 4. Onboarding acceptance criteria

- [ ] Fresh clone + `./scripts/isolated/onboard.sh` produces a working local app.
- [ ] No `sudo`, no global install, no systemd, no Docker required.
- [ ] Re-running onboarding is safe and preserves existing data.
- [ ] Choosing rules-only yields a valid report without any model.
- [ ] Choosing Ollama downloads models into `.local/models` and passes health.
- [ ] Web onboarding reaches the same state as CLI onboarding.
- [ ] Provider-down state shows the exact start command and a retry.
- [ ] Interrupted model pull can be resumed.
- [ ] Onboarding state survives restart and can be reset.
- [ ] Smoke test proves parse → rules → LLM → report → schema validation.
- [ ] All onboarding requests stay on loopback.
- [ ] Auth-enabled onboarding creates one admin, shows recovery codes once, and
      leaves `data/bootstrap.token` removed.
- [ ] LAN mode refuses to complete without TLS (or trusted proxy) and an admin.
- [ ] Container mode installs a runtime only after explicit confirmation and
      reaches the same onboarding state as project-local mode.
- [ ] Both project-local and container onboarding produce identical
      `data/onboarding.json` schema.
