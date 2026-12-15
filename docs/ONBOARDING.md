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

Non-interactive and resumable:

```bash
./scripts/isolated/onboard.sh --yes --offline --runtime none --skip-llm-smoke
./scripts/isolated/onboard.sh --json --force
```

Flags (implemented by `scripts/isolated/onboard.py`):

| Flag | Meaning |
|---|---|
| `--yes` | non-interactive; accepted for scripts (the flow never prompts today) |
| `--json` | one `{ok, data}` or `{ok: false, error}` object on stdout |
| `--dry-run` | print the plan; writes nothing |
| `--force` | rerun after a completed setup |
| `--offline` | skip provider start and model pull |
| `--runtime` | `auto`, `ollama`, `llamacpp`, `external`, `none` |
| `--skip-tools` | do not bootstrap the project-local toolchain |
| `--skip-llm-smoke` | rules-only smoke even when a model is reachable |

The flow is idempotent: rerunning continues from `onboarding.json`, and a
completed state answers with “already complete” until `--force`. Missing
toolchain, unreachable provider, failed model pull, and low disk each produce a
one-line cause plus a next command; a failed LLM smoke is recorded as a note and
never fails setup.

| Recovery codes shown | Require “I saved these codes” before continuing |
| Container mode selected | Install runtime only after explicit confirmation |
| Non-interactive mode | Fail fast with actionable exit code; never prompt |

### 2.4 CLI implementation

- `scripts/isolated/onboard.sh` — thin bash wrapper around
  `scripts/isolated/onboard.py`. The Python module owns state, probes, model
  pulls, smoke tests, JSON envelopes, and error messages; the wrapper only
  bootstraps the toolchain when `.venv` is missing.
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
| 3 | **Runtime** | Execution: project-local or containers (Docker / Kiri / Podman); then Ollama / llama.cpp / external / rules-only; start command; test connection. Container detection never installs anything: an unavailable runtime shows the manual command and a “Use project-local instead” fallback. |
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
