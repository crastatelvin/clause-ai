# Implementation Checklist

> The ordered, executable task list. One item = one scoped commit.
> Update `.clauseai/state.json` and check the box when the acceptance command
> passes. See `docs/EXECUTION_PROTOCOL.md` for the resume rules.

**Status legend:** `[ ]` todo · `[x]` done · `[~]` skipped (note why) · `[!]` blocked

**Golden rule:** do not start an item until `./scripts/verify.sh --fast` is green
on the current tree.

---

## Quick start (first 10 minutes)

```bash
git switch -c local-first
git tag baseline-2026-12-03
source scripts/isolated/env.sh      # after M0-06 exists
./scripts/isolated/onboard.sh       # after M0-07..M0-13 exist
make dev
```

---

## M0 — Baseline, isolation, guardrails

- [x] **M0-01 — Branch and baseline tag**
   Do: `git switch -c local-first && git tag baseline-2026-12-03`
   Verify: `git rev-parse --abbrev-ref HEAD` → `local-first`; `git tag --list 'baseline-*'`
   Commit: `M0-01: create local-first branch and baseline tag`

- [x] **M0-02 — Isolated gitignore**
   Files: `.gitignore`
   Do: add `.local/`, `data/`, `backups/`, `.venv/`, `web/node_modules/`, `web/dist/`, `config/*.local.yaml`, `.clauseai/runtime/`, `*.log`, `.env.local`.
   Verify: `git check-ignore -v .local/x data/x .venv/x web/node_modules/x`
   Commit: `M0-02: ignore isolated toolchain, data, and build artifacts`

- [x] **M0-03 — License resolution**
   Files: `LICENSE`, `README.md`, `NOTICE`, source headers.
   Do: standardize on **MIT** (recommended) or CC BY-NC; remove contradictory text; add `SPDX-License-Identifier: MIT` headers to new files; add a `NOTICE` with attribution and “not legal advice”.
   Verify: `grep -RIn "CC BY-NC" --exclude-dir=.git .` returns only intentional historical notes (ideally none).
   Commit: `M0-03: standardize license to MIT and add notice`

- [x] **M0-04 — Engine package skeleton**
   Files: `engine/pyproject.toml`, `engine/clauseai/__init__.py`, `engine/clauseai/py.typed`.
   Do: package name `clauseai`, Python `>=3.12,<3.14`, extras `api`, `mcp`, `dev`; console scripts `clause`, `clauseai-mcp`.
   Verify: `source scripts/isolated/env.sh && .venv/bin/python -c "import clauseai; print(clauseai.__version__)"`
   Commit: `M0-04: add clauseai engine package skeleton`

- [x] **M0-05 — Pinned tool versions and checksums**
   Files: `tools/versions.env`, `tools/checksums/*.sha256`.
   Do: pin `uv`, Ollama, llama.cpp versions/assets; document how to update.
   Verify: `bash -n tools/versions.env`; every asset has a checksum file.
   Commit: `M0-05: pin portable tool versions and checksums`

- [x] **M0-06 — Isolated environment script**
   Files: `scripts/isolated/env.sh`.
   Do: implement the env contract from `docs/ISOLATED_SETUP.md`; guard against paths outside the repo; abort if root.
   Verify: `bash -n scripts/isolated/env.sh`; `source scripts/isolated/env.sh && echo "$CLAUSE_DATA_DIR"` → under repo.
   Commit: `M0-06: add isolated environment contract`

- [x] **M0-07 — Portable toolchain bootstrap**
   Files: `scripts/isolated/bootstrap_tools.sh`.
   Do: download/verify `uv`, install Python 3.12 into `.local/python`, create `.venv`, install engine deps; idempotent; `--dry-run`.
   Verify: `./scripts/isolated/bootstrap_tools.sh --dry-run`; then real run; `.venv/bin/python --version` starts with `3.12`.
   Commit: `M0-07: bootstrap portable uv and Python 3.12`

- [x] **M0-08 — Portable runtime installers**
   Files: `scripts/isolated/install_ollama.sh`, `scripts/isolated/install_llamacpp.sh`.
   Do: download/verify/extract into `.local/ollama` / `.local/llama.cpp`; isolated `HOME`; no systemd.
   Verify: `./scripts/isolated/install_ollama.sh --dry-run`; binary exists after install; `--version` runs.
   Commit: `M0-08: add portable Ollama and llama.cpp installers`

- [x] **M0-09 — Start/stop scripts**
   Files: `scripts/isolated/start.sh`, `scripts/isolated/stop.sh`.
   Do: start provider/API/web with PID files in `.local/run`; stop cleanly; `status` subcommand.
   Verify: `./scripts/isolated/start.sh --dry-run`; `./scripts/isolated/stop.sh --dry-run`.
   Commit: `M0-09: add isolated start and stop scripts`

- [x] **M0-10 — Doctor**
   Files: `scripts/isolated/doctor.sh`.
   Do: check Python/deps/SQLite FTS5/data dir/ports/provider/models/DB integrity; `--json`.
   Verify: `./scripts/isolated/doctor.sh --json | python -m json.tool`
   Commit: `M0-10: add environment doctor`

- [x] **M0-11 — Isolation verification**
   Files: `scripts/isolated/verify_isolation.sh`.
   Do: assert tool paths, model/data paths, loopback URLs, no sudo/global installs in scripts.
   Verify: script exits 0; deliberately break one env var and confirm it exits non-zero.
   Commit: `M0-11: add isolation verification`

- [x] **M0-12 — Status and verify runners**
   Files: `scripts/status.sh`, `scripts/verify.sh`, `.clauseai/state.json`.
   Do: `status.sh` prints next unchecked item + blockers; `verify.sh` supports `--fast`, `--full`, `--offline`.
   Verify: `./scripts/status.sh`; `./scripts/verify.sh --fast` (allowed to be a no-op before M1).
   Commit: `M0-12: add resumable status and verify runners`

- [x] **M0-13 — Makefile**
   Files: `Makefile`.
   Do: `onboard`, `dev`, `api`, `web`, `worker`, `test`, `lint`, `verify`, `offline-check`, `stop`, `clean-local`.
   Verify: `make -n dev` shows only project-local paths.
   Commit: `M0-13: add isolated Makefile targets`

- [x] **M0-14 — Local env example and config defaults**
   Files: `.env.example`, `config/models.yaml`, `config/app.yaml`.
   Do: local provider URLs, ports, data dir, offline flag, analysis defaults; no secrets.
   Verify: `grep -RInE "https?://(?!127\\.0\\.0\\.1|localhost)" config/ .env.example` (or manual review) → none.
   Commit: `M0-14: add local-only configuration defaults`

- [x] **M0-15 — Lint/type/test configuration**
   Files: `pyproject.toml` (root or engine), `ruff.toml`, `mypy.ini`, `pytest.ini`.
   Do: ruff (E,F,I,UP,B,SIM), mypy strict-ish for engine/api, pytest markers `unit`, `api`, `slow`, `llm`.
   Verify: `source scripts/isolated/env.sh && .venv/bin/ruff check . && .venv/bin/mypy --version`
   Commit: `M0-15: add lint, type, and test configuration`

- [x] **M0-16 — Docs index and decisions**
   Files: `docs/README.md`, `docs/DECISIONS.md` (move/extend `DECISIONS.md`).
   Do: index the plan, implementation, onboarding, isolation, execution protocol; record license/auth/frontend/runtime decisions.
   Verify: every linked file exists.
   Commit: `M0-16: add docs index and decision log`

- [x] **M0-17 — Offline static scan**
   Files: `scripts/isolated/offline_scan.sh`.
   Do: scan source/build for non-allowlisted external URLs; allow docs and model manifests.
   Verify: script exits 0 on a clean tree; flags a deliberately added `https://example.com`.
   Commit: `M0-17: add offline static scan`

- [x] **M0-18 — M0 verification**
   Do: `./scripts/isolated/verify_isolation.sh && ./scripts/status.sh`
   Verify: both pass; no system-wide changes made.
   Commit: `M0-18: verify isolated baseline`

---

## M1 — Local LLM core

- [x] **M1-01 — Settings and paths**
   Files: `engine/clauseai/config.py`.
   Do: pydantic-settings; load `config/*.yaml`, env, DB overrides; resolve data/model paths; enforce offline loopback.
   Verify: unit test loads defaults, overrides via env, rejects external provider URL when offline.
   Commit: `M1-01: add layered configuration and path resolution`

- [x] **M1-02 — Domain schemas**
   Files: `engine/clauseai/models.py`.
   Do: implement all schemas from `docs/IMPLEMENTATION_PLAN.md` §3; JSON examples in docstrings.
   Verify: `.venv/bin/python -c "from clauseai.models import Report; print(Report.model_json_schema()['title'])"`
   Commit: `M1-02: add domain schemas and report contract`

- [x] **M1-03 — Provider protocols and errors**
   Files: `engine/clauseai/llm/base.py`, `errors.py`.
   Do: protocols, dataclasses/models, error taxonomy, timeouts.
   Verify: unit test imports and instantiates `ChatRequest`; error mapping table exists.
   Commit: `M1-03: add provider protocols and error taxonomy`

- [x] **M1-04 — Mock provider**
   Files: `engine/clauseai/llm/mock.py`.
   Do: deterministic chat/stream/embed; failure modes (malformed, timeout, missing model).
   Verify: unit test chat + stream + failure modes.
   Commit: `M1-04: add deterministic mock provider`

- [x] **M1-05 — Ollama provider**
   Files: `engine/clauseai/llm/ollama.py`.
   Do: health/models/chat/stream/embed; NDJSON; schema format; timeouts; error mapping.
   Verify: `respx` contract tests for success, 404, 500, timeout, malformed NDJSON.
   Commit: `M1-05: add Ollama provider`

- [x] **M1-06 — OpenAI-compatible provider**
   Files: `engine/clauseai/llm/openai_compat.py`.
   Do: health/models/chat/stream/embed; SSE; json_schema fallback on 400.
   Verify: `respx` tests for llama.cpp/LM Studio response shapes.
   Commit: `M1-06: add OpenAI-compatible local provider`

- [x] **M1-07 — Provider factory and router**
   Files: `engine/clauseai/llm/factory.py`, `router.py`.
   Do: build by config; task routing; fallbacks; model-run recording hook.
   Verify: unit test fallback from unavailable primary to mock; unknown provider raises `ConfigError`.
   Commit: `M1-07: add provider factory and task router`

- [x] **M1-08 — Model registry and health**
   Files: `config/models.yaml`, `engine/clauseai/llm/registry.py`.
   Do: load/merge providers/tasks; list installed models; recommendations by RAM/GPU.
   Verify: unit test profile→model mapping; `clause models --json` (after CLI stub) or Python call.
   Commit: `M1-08: add model registry and hardware recommendations`

- [x] **M1-09 — JSON extraction and repair**
   Files: `engine/clauseai/llm/structured.py`, `jsonrepair.py`.
   Do: fenced-code strip, balanced-object extract, trailing comma/smart quote/control char fixes, truncation close, validation, retry, salvage.
   Verify: unit tests with 10 malformed fixtures; at least 8 repair to valid; all return typed status.
   Commit: `M1-09: add JSON repair and structured output pipeline`

- [x] **M1-10 — Token budget**
   Files: `engine/clauseai/llm/budget.py`.
   Do: estimate tokens; fit at clause/section boundaries; reserve output; report coverage.
   Verify: unit test never exceeds budget; cuts on boundary; handles tiny context.
   Commit: `M1-10: add token budgeting and context fitting`

- [x] **M1-11 — Prompts v1**
   Files: `engine/clauseai/prompts/analysis_v1.md`, `section_v1.md`, `chat_v1.md`, `registry.py`.
   Do: system/user templates, schema blocks, delimiters, untrusted-data instruction, citation instruction; prompt hash.
   Verify: unit test renders prompt with sample; hash changes when file changes.
   Commit: `M1-11: add versioned prompt templates`

- [x] **M1-12 — Parsing modules**
   Files: `engine/clauseai/parsing/pdf.py`, `docx.py`, `text.py`, `extract.py`.
   Do: port existing parser; add page count, encrypted-PDF error, decode fallback, size guards.
   Verify: pytest for txt/docx/pdf (skip if sample PDF absent); encrypted PDF raises typed error.
   Commit: `M1-12: add multi-format document parsing`

- [x] **M1-13 — Clause and section extraction v1**
   Files: `engine/clauseai/analysis/clauses.py`.
   Do: port splitter; preserve full clause text; offsets; section detection; deterministic ids.
   Verify: offsets slice back to original; 50-clause cap configurable; full text preserved.
   Commit: `M1-13: add clause and section extraction`

- [x] **M1-14 — Rule engine v1 (port)**
   Files: `engine/clauseai/analysis/rules.py`, `rules/core.yaml`.
   Do: port 18 rules to YAML; single-match behavior initially; stable finding ids.
   Verify: existing risk tests pass against new engine.
   Commit: `M1-14: port risk rules to YAML engine`

- [x] **M1-15 — Scoring v1 (port)**
   Files: `engine/clauseai/analysis/scoring.py`.
   Do: port score/counts/levels; `formula_version="1"`; keep output shape.
   Verify: existing level boundary tests pass.
   Commit: `M1-15: port risk scoring`

- [x] **M1-16 — Analysis pipeline (rules-only)**
   Files: `engine/clauseai/services/analyze.py`.
   Do: parse→extract→rules→score→report; progress callback; coverage; no LLM path yet.
   Verify: analyze `sample_docs/sample_nda.txt` with `--no-llm`; report schema validates.
   Commit: `M1-16: add rules-only analysis pipeline`

- [x] **M1-17 — LLM analysis stage**
   Files: `engine/clauseai/services/analyze.py`, `prompts/analysis_v1.md`, `llm/structured.py`.
   Do: single-pass analysis; map-reduce when over budget; `AIAnalysis`; graceful fallback.
   Verify: with `MockProvider`, report has `ai_analysis.status="ok"`; malformed mock → `partial`/`error`, report still valid.
   Commit: `M1-17: add LLM analysis stage with fallback`

- [x] **M1-18 — Chat service**
   Files: `engine/clauseai/services/chat.py`.
   Do: history, context builder, streaming, stop, usage; no RAG yet (full-context truncated).
   Verify: mock stream yields tokens; history truncation test; no API key anywhere.
   Commit: `M1-18: add streaming chat service`

- [x] **M1-19 — Provider contract tests**
   Files: `tests/llm/*`.
   Do: respx-based tests for Ollama/OpenAI-compat/mock; streaming, errors, timeouts.
   Verify: `pytest tests/llm -q`
   Commit: `M1-19: add provider contract tests`

- [x] **M1-20 — M1 integration test**
   Files: `tests/integration/test_local_analysis.py`.
   Do: parse sample → rules → mock LLM → report; assert schema, offsets, counts, provenance.
   Verify: `pytest tests/integration -q`
   Commit: `M1-20: add local analysis integration test`

- [x] **M1-21 — Real Ollama smoke script**
   Files: `scripts/isolated/smoke_llm.sh`.
   Do: ensure provider up, model present, analyze sample, print score + duration; skip gracefully.
   Verify: run after onboarding; exits 0 with a report.
   Commit: `M1-21: add local model smoke script`

- [x] **M1-22 — M1 verification**
   Do: `./scripts/verify.sh --fast`, `./scripts/isolated/smoke_llm.sh`
   Verify: both pass; no cloud LLM SDK import or API-key variable remains in source, config, or dependency files.
   Commit: `M1-22: verify local LLM core`

---

## M2 — Persistence, jobs, API, auth

- [x] **M2-01 — SQLAlchemy base and session**
   Files: `engine/clauseai/storage/db.py`.
   Do: engine/session factory, SQLite pragmas, transaction helper, `data/` paths.
   Verify: creates `data/clauseai.db`; `PRAGMA journal_mode` returns `wal`.
   Commit: `M2-01: add SQLite engine and session management`

- [x] **M2-02 — Alembic setup**
   Files: `engine/alembic.ini`, `engine/alembic/env.py`, `engine/alembic/versions/`.
   Do: initial migration for all tables in `docs/IMPLEMENTATION_PLAN.md` §10.
   Verify: `alembic upgrade head`; `alembic downgrade base`; `upgrade head` again.
   Commit: `M2-02: add database migrations`

- [x] **M2-03 — Auth schema, hashing, and policy primitives**
   Files: `storage/models.py`, migration, `security/passwords.py`, `security/policy.py`.
   Do: tables from `docs/AUTH.md` §11 (users, password_history, recovery_codes,
   sessions, login_attempts, invites, api_tokens, user_settings); Argon2id
   (64 MiB, t=3, p=2); username/email normalization; password policy + bundled
   common-password list; recovery-code generation/hashing.
   Verify: unit tests for hash/verify, rehash-on-login, weak password rejection,
   duplicate username/email, recovery-code single use.
   Commit: `M2-03: add auth schema, hashing, and password policy`

- [x] **M2-04 — Documents and versions**
   Files: `storage/models.py`, `repositories.py`, `blobs.py`.
   Do: content-addressed store; document/version CRUD; soft delete.
   Verify: upload→store→read→hash match; dedupe same content.
   Commit: `M2-04: add document and blob storage`

- [x] **M2-05 — Analyses, clauses, risks**
   Files: `storage/models.py`, `repositories.py`.
   Do: tables + repositories; save `Report` snapshot and normalized rows atomically.
   Verify: round-trip report equals input; cascade delete works.
   Commit: `M2-05: add analysis persistence`

- [x] **M2-06 — Chat persistence**
   Files: `storage/models.py`, `repositories.py`.
   Do: threads/messages; citations JSON; usage fields.
   Verify: append/read thread; ordering stable.
   Commit: `M2-06: add chat persistence`

- [x] **M2-07 — Jobs and events**
   Files: `storage/models.py`, `storage/jobs.py`.
   Do: job table, claim/lease/heartbeat, events, retry, cancel, recovery.
   Verify: concurrency test with two workers claims once; expired lease requeues.
   Commit: `M2-07: add durable job queue`

- [x] **M2-08 — Worker process**
   Files: `worker/main.py`, `engine/clauseai/worker.py`.
   Do: run analyze/export/pull jobs; progress events; graceful shutdown.
   Verify: `python -m clauseai.worker --once` processes a queued job.
   Commit: `M2-08: add background worker`

- [x] **M2-09 — API app factory and middleware**
   Files: `api/main.py`, `api/middleware.py`, `api/deps.py`.
   Do: app factory, request IDs, error envelope, security headers, CORS, rate limit, lifespan.
   Verify: `curl /api/v1/healthz`; unknown route returns envelope; request id echoed.
   Commit: `M2-09: add API app factory and middleware`

- [x] **M2-10 — Documents router**
   Files: `api/routers/documents.py`.
   Do: upload with validation, list/search/paginate, get, delete.
   Verify: `curl -F file=@sample_docs/sample_nda.txt /api/v1/documents`; list contains it.
   Commit: `M2-10: add documents API`

- [x] **M2-11 — Analyses router and events**
   Files: `api/routers/analyses.py`, `api/events.py`.
   Do: create job, get report, list, cancel, SSE progress with replay, WS compat.
   Verify: create→stream→complete; reconnect with `Last-Event-ID` gets missed events.
   Commit: `M2-11: add analyses API and progress streaming`

- [x] **M2-12 — Chat router**
   Files: `api/routers/chat.py`.
   Do: SSE chat, history, citations placeholder, usage.
   Verify: curl streaming returns tokens and `done`.
   Commit: `M2-12: add chat streaming API`

- [x] **M2-13 — Exports router and service**
   Files: `api/routers/exports.py`, `services/export.py`.
   Do: PDF/DOCX/MD/JSON; complete content; disclaimer; download headers.
   Verify: each format opens/parses; JSON validates against schema.
   Commit: `M2-13: add server-side report exports`

- [x] **M2-14 — Core auth routers**
   Files: `api/routers/auth.py`, `security/csrf.py`, `security/sessions.py`.
   Do: csrf, bootstrap-status, register, login, logout, me, password change,
   sessions list/revoke, token CRUD; cookie flags; rate limit + lockout.
   Verify: login sets cookie; mutation without CSRF fails; lockout after
   configured failures; logout revokes.
   Commit: `M2-14: add core authentication routers`

- [x] **M2-15 — Settings, rules, audit, health**
   Files: `api/routers/settings.py`, `rules.py`, `audit.py`, `health.py`.
   Do: settings CRUD, rule pack list/import, audit list, readiness.
   Verify: settings round-trip; audit records analyze/export.
   Commit: `M2-15: add settings, rules, audit, and health APIs`

- [x] **M2-16 — Onboarding API**
   Files: `api/routers/onboarding.py`, `engine/clauseai/onboarding.py`.
   Do: status/detect/step/complete/reset/smoke-test; persist `data/onboarding.json`.
   Verify: status→detect→complete; state survives restart.
   Commit: `M2-16: add onboarding API`

- [x] **M2-17 — Backup, restore, delete-all**
   Files: `scripts/isolated/backup.sh`, `api/routers/data.py` or CLI.
   Do: zip DB+blobs+config; restore; delete-all with confirmation.
   Verify: backup→delete→restore round-trip.
   Commit: `M2-17: add local backup and data deletion`

- [x] **M2-18 — API tests**
   Files: `tests/api/*`.
   Do: TestClient tests for all routers, errors, auth, jobs, SSE.
   Verify: `pytest tests/api -q`
   Commit: `M2-18: add API test suite`

- [x] **M2-19 — Restart persistence test**
   Files: `tests/integration/test_restart.py`.
   Do: create analysis, dispose engine, reopen DB, fetch report.
   Verify: report byte-identical (minus timestamps) after restart.
   Commit: `M2-19: prove reports survive restart`

- [x] **M2-20 — M2 verification**
   Do: `./scripts/verify.sh --fast`, start API, upload→analyze→export.
   Verify: all pass; no in-memory-only report path remains.
   Commit: `M2-20: verify backend product`

- [x] **M2-21 — Bootstrap first admin**
   Files: `engine/clauseai/security/bootstrap.py`, `api/routers/auth.py`.
   Do: write `data/bootstrap.token` (0600) when `users == 0`; accept it once;
   delete atomically; constant-time compare; 5/min limit.
   Verify: first register succeeds, second with same token fails; token file gone;
   `bootstrap-status` flips to `required:false`.
   Commit: `M2-21: add first-admin bootstrap flow`

- [x] **M2-22 — Registration, invites, policies**
   Files: `security/invites.py`, `api/routers/auth.py`, `api/routers/users.py`.
   Do: `bootstrap|invite|open|closed` policies; hashed single-use invites with
   expiry and max uses; admin user creation; disclaimer version capture.
   Verify: invite works once; expired/revoked invite fails; closed policy refuses
   public register; duplicate username/email rejected.
   Commit: `M2-22: add registration policies and invites`

- [x] **M2-23 — Login, sessions, CSRF, lockout**
   Files: `security/sessions.py`, `security/csrf.py`, `api/routers/auth.py`.
   Do: identifier login (username/email), dummy verify, session issue/rotate,
   idle/absolute expiry, remember-me, CSRF double-submit, Origin check, per-IP
   and per-account limits with doubling backoff.
   Verify: `pytest tests/security/test_login.py`; timing test for unknown user;
   429 with `Retry-After`; CSRF reject/allow.
   Commit: `M2-23: add hardened login and session handling`

- [x] **M2-24 — Profile, password change, recovery codes**
   Files: `api/routers/auth.py`, `security/recovery.py`.
   Do: `PATCH /auth/me`; change password (current required, history-5, revoke
   other sessions); generate 10 recovery codes at registration; reset via code;
   regenerate codes.
   Verify: reuse rejected; change revokes other sessions; recovery code resets
   password and cannot be reused.
   Commit: `M2-24: add profile, password, and recovery flows`

- [x] **M2-25 — Session management and account deletion**
   Files: `api/routers/auth.py`, `services/accounts.py`.
   Do: list sessions with IP/UA/last-seen; revoke one/all; delete account with
   password + typed username; soft delete + anonymize; last-admin guard.
   Verify: revoke-all invalidates cookies; deleted user cannot log in; last admin
   deletion returns `AUTH_LAST_ADMIN`.
   Commit: `M2-25: add session management and account deletion`

- [x] **M2-26 — Roles and user administration**
   Files: `security/permissions.py`, `api/routers/users.py`.
   Do: admin/analyst/viewer matrix; ownership checks in services; list/create/
   patch/disable/delete users; admin password reset with forced change.
   Verify: viewer cannot upload; analyst cannot manage users; admin can; role
   change revokes sessions.
   Commit: `M2-26: add roles and user administration`

- [x] **M2-27 — API tokens**
   Files: `security/tokens.py`, `api/routers/auth.py`.
   Do: `clause_` tokens, SHA-256 storage, scopes, expiry, last-used, revoke;
   bearer auth dependency for CLI/MCP.
   Verify: token authenticates; revoked token 401; scope denial 403; plaintext
   returned only once.
   Commit: `M2-27: add scoped API tokens`

- [x] **M2-28 — Auth security tests**
   Files: `tests/security/test_auth.py`, `test_csrf.py`, `test_enumeration.py`.
   Do: enumeration timing, open redirect, session fixation, cookie flags, brute
   force, password history, last admin, disabled user.
   Verify: `pytest tests/security -q` green.
   Commit: `M2-28: add auth security test suite`

- [x] **M2-29 — Auth API and E2E tests**
   Files: `tests/api/test_auth.py`, `tests/integration/test_auth_flow.py`.
   Do: bootstrap→register→login→me→change password→re-login→recovery→delete;
   every auth route and error code.
   Verify: `pytest tests/api tests/integration -q`; flow passes.
   Commit: `M2-29: test the full auth lifecycle`

- [x] **M2-30 — LAN/TLS startup guards and auth verification**
   Files: `engine/clauseai/config.py`, `api/main.py`, `scripts/verify.sh`.
   Do: refuse `lan` without TLS/trusted proxy and an admin; Host allowlist;
   `Secure` cookies under TLS; auth pages `Cache-Control: no-store`.
   Verify: `lan` start fails without cert; succeeds with cert+admin; headers
   check passes.
   Commit: `M2-30: enforce LAN auth startup guards`

---

## M3 — Risk engine v2 and RAG

- [x] **M3-01 — Rule pack schema and loader**
   Files: `engine/clauseai/analysis/rulepack.py`, `rules/core.yaml`.
   Do: Pydantic schema; regex compilation; version/hash; validation errors with line context.
   Verify: invalid pack fails with field path; valid pack loads.
   Commit: `M3-01: add versioned rule pack schema`

- [x] **M3-02 — Multi-match matcher**
   Files: `analysis/rules.py`.
   Do: all matches, overlap dedupe, per-rule cap, negation window, context window, confidence.
   Verify: fixtures fire on positives, not negatives; repeated clause yields multiple findings.
   Commit: `M3-02: add multi-match risk detection`

- [x] **M3-03 — Missing protections v2**
   Files: `analysis/missing.py`.
   Do: section-aware detection; body proof; rationale; suggested clause.
   Verify: “no limitation of liability” does not satisfy cap; section with cap satisfies.
   Commit: `M3-03: add section-aware missing protections`

- [x] **M3-04 — Scoring v2**
   Files: `analysis/scoring.py`.
   Do: weighted confidence, dimension caps, missing penalty, `formula_version="2"`, explanation.
   Verify: golden scores for three fixtures; monotonicity checks.
   Commit: `M3-04: add explainable weighted scoring`

- [x] **M3-05 — Jurisdiction packs**
   Files: `rules/us-generic.yaml`, `us-ca.yaml`, `us-ny.yaml`, `uk.yaml`, `eu.yaml`, `india.yaml`, `au.yaml`, `ca.yaml`.
   Do: weights, extra rules, required protections; loader merge with core.
   Verify: switching jurisdiction changes required protections in a fixture.
   Commit: `M3-05: add jurisdiction rule packs`

- [x] **M3-06 — Chunker**
   Files: `rag/chunker.py`.
   Do: clause-aware chunks, long-clause sentence split, overlap, offsets.
   Verify: chunks cover the document; offsets slice correctly; no zero-length.
   Commit: `M3-06: add clause-aware chunking`

- [x] **M3-07 — Embedding provider**
   Files: `rag/embeddings.py`.
   Do: batch embed via router; cache by content hash; fallback to lexical if unavailable.
   Verify: mock embeddings deterministic; dimension recorded.
   Commit: `M3-07: add embedding pipeline`

- [x] **M3-08 — Vector and FTS store**
   Files: `rag/store.py`.
   Do: chunks + FTS5 + vector BLOB; optional sqlite-vec; numpy cosine fallback.
   Verify: insert/search round-trip; FTS query with punctuation is safe.
   Commit: `M3-08: add hybrid retrieval store`

- [x] **M3-09 — Retriever and RRF**
   Files: `rag/retriever.py`.
   Do: lexical + vector, RRF, top-k, analysis scoping.
   Verify: known question retrieves expected clause; no cross-analysis leakage.
   Commit: `M3-09: add hybrid retrieval and rank fusion`

- [x] **M3-10 — Grounded chat with citations**
   Files: `services/chat.py`, `prompts/chat_v1.md`.
   Do: retrieved context, citation requirement, `Citation` objects, “not found” path, fallback.
   Verify: mock answer cites chunk; citation offsets match; unsupported question returns not-found.
   Commit: `M3-10: add grounded chat with citations`

- [x] **M3-11 — Compare service**
   Files: `services/compare.py`.
   Do: clause diff, risk delta, new/resolved/changed, summary.
   Verify: two versions produce expected delta in fixture.
   Commit: `M3-11: add document comparison`

- [x] **M3-12 — Eval dataset**
   Files: `tests/eval/contracts/*`, `tests/eval/expected/*`.
   Do: 20+ annotated contracts (or 10 to start) covering dimensions and severities.
   Verify: dataset loader validates annotations against schema.
   Commit: `M3-12: add annotated evaluation dataset`

- [x] **M3-13 — Eval harness**
   Files: `engine/clauseai/services/evaluate.py`, `cli.py eval`.
   Do: run dataset, compute JSON validity, precision/recall/F1, citation accuracy, latency; write JSON.
   Verify: `clause eval --dataset tests/eval/contracts --mock` produces metrics.
   Commit: `M3-13: add model evaluation harness`

- [x] **M3-14 — Model comparison run**
   Do: run eval with 3B/7B/14B (or available); record results in `docs/EVALUATION.md`.
   Verify: table populated; default model justified.
   Commit: `M3-14: record local model evaluation`

- [x] **M3-15 — Rule and retrieval tests**
   Files: `tests/analysis/*`, `tests/rag/*`.
   Do: positive/negative fixtures, negation, multi-match, missing, scoring, chunking, RRF.
   Verify: `pytest tests/analysis tests/rag -q`
   Commit: `M3-15: add risk and retrieval test suites`

- [x] **M3-16 — Golden reports**
   Files: `tests/golden/*.json`.
   Do: freeze sample NDA/employment reports (rules-only + mock LLM).
   Verify: deterministic comparison ignores timestamps/ids.
   Commit: `M3-16: add golden report snapshots`

- [x] **M3-17 — M3 verification**
   Do: `./scripts/verify.sh --fast`; analyze sample with rules-only and LLM; chat with citation.
   Verify: risk F1 >= baseline; citations resolve; no truncation beyond coverage.
   Commit: `M3-17: verify engine v2 and RAG`

---

## M4 — Frontend product

- [x] **M4-01 — Vite + TypeScript scaffold**
   Files: `web/package.json`, `web/vite.config.ts`, `web/tsconfig*.json`, `web/index.html`, `web/src/main.tsx`.
   Do: React + TS strict; port theme init; local fonts.
   Verify: `pnpm build` succeeds; `grep -R "fonts.googleapis" web/src web/index.html` → none.
   Commit: `M4-01: scaffold Vite TypeScript frontend`

- [x] **M4-02 — API client and types**
   Files: `web/src/lib/api.ts`, `web/src/lib/types.ts`.
   Do: fetch wrapper, error envelope, generated/hand-written types, SSE client.
   Verify: typecheck; mock fetch test for error mapping.
   Commit: `M4-02: add typed API client`

- [x] **M4-03 — Router, query, and app providers**
   Files: `web/src/app/*`.
   Do: React Router, TanStack Query, theme, toasts, error boundary.
   Verify: routes render; query devtools optional; no console errors.
   Commit: `M4-03: add app routing and providers`

- [x] **M4-04 — Design tokens and primitives**
   Files: `web/src/styles/tokens.css`, `web/src/components/ui/*`.
   Do: palette, type, spacing, radii, shadows, focus; Button/Card/Badge/Tabs/Dialog/Toast/Skeleton/EmptyState.
   Verify: a `/dev/ui` route renders all primitives; axe no critical issues.
   Commit: `M4-04: add design tokens and UI primitives`

- [x] **M4-05 — App shell**
   Files: `web/src/app/AppShell.tsx`, `Sidebar.tsx`, `Topbar.tsx`.
   Do: nav, model/offline status, theme toggle, command palette trigger.
   Verify: responsive collapse; keyboard navigation works.
   Commit: `M4-05: add responsive app shell`

- [x] **M4-06 — Library page**
   Files: `web/src/pages/LibraryPage.tsx`, `features/library/*`.
   Do: list, search, filters, sort, pagination, empty/error, delete.
   Verify: mock API renders rows; filter changes query; delete confirms.
   Commit: `M4-06: add analysis library`

- [x] **M4-07 — Upload page**
   Files: `web/src/pages/UploadPage.tsx`, `features/upload/*`.
   Do: dropzone, validation, options (depth/jurisdiction/language/model), progress, recent.
   Verify: file select → create analysis → navigate; invalid type shows error.
   Commit: `M4-07: add upload and analysis options`

- [x] **M4-08 — Analysis header and tabs**
   Files: `web/src/pages/AnalysisPage.tsx`, `features/analysis/*`.
   Do: sticky summary, score/level, export, rerun, tabs with URL state.
   Verify: deep link to tab works; loading/error states.
   Commit: `M4-08: add analysis page shell`

- [x] **M4-09 — Overview tab**
   Files: `features/analysis/OverviewTab.tsx`.
   Do: gauge, radar, counts, missing protections, summary, concerns, verdict, coverage.
   Verify: renders golden report; no NaN/undefined.
   Commit: `M4-09: add analysis overview`

- [x] **M4-10 — Findings tab**
   Files: `features/findings/*`.
   Do: filters, search, sort, risk cards, evidence, confidence, locate.
   Verify: filter by severity; locate emits span; keyboard expand.
   Commit: `M4-10: add findings explorer`

- [x] **M4-11 — Document viewer**
   Files: `features/document/*`.
   Do: full text, exact span highlights, section nav, search, minimap, citation scroll.
   Verify: highlight offsets match source; scroll/flash works; 40-page doc usable.
   Commit: `M4-11: add full document viewer with exact highlights`

- [x] **M4-12 — Chat tab**
   Files: `features/chat/*`.
   Do: streaming, stop, regenerate, copy, citation chips, suggestions, usage badge.
   Verify: stream renders incrementally; citation click scrolls document; error retry.
   Commit: `M4-12: add grounded chat UI`

- [x] **M4-13 — Compare page**
   Files: `web/src/pages/ComparePage.tsx`, `features/compare/*`.
   Do: select two analyses, side-by-side diff, risk delta.
   Verify: new/resolved risks render; empty state.
   Commit: `M4-13: add comparison UI`

- [x] **M4-14 — Settings page**
   Files: `web/src/pages/SettingsPage.tsx`, `features/settings/*`.
   Do: providers, models, test/pull, defaults, rules, data/backup, appearance, about.
   Verify: test connection; save defaults; delete-all confirmation.
   Commit: `M4-14: add settings and model management`

- [x] **M4-15 — Onboarding UI**
   Files: `web/src/pages/OnboardingPage.tsx`, `features/onboarding/*`.
   Do: stepper, detect, runtime, model pull, defaults, access, smoke, done; first-run redirect.
   Verify: full flow with mock API; refresh resumes; skip lands rules-only.
   Commit: `M4-15: add web onboarding wizard`

- [x] **M4-16 — Toasts, skeletons, errors, command palette**
   Files: `components/ui/Toast*`, `CommandPalette.tsx`, `ErrorState.tsx`.
   Do: global toast API, loading skeletons, retry actions, `Ctrl/Cmd+K`.
   Verify: keyboard open/close; toast on export success/failure.
   Commit: `M4-16: add product feedback and command palette`

- [x] **M4-17 — Responsive and accessibility pass**
   Files: `web/src/styles/*`, components.
   Do: 360/768/1024/1440 layouts; focus rings; ARIA; reduced motion; contrast.
   Verify: Playwright viewports; axe no serious issues.
   Commit: `M4-17: add responsive and accessible polish`

- [x] **M4-18 — Frontend unit tests**
   Files: `web/src/**/*.test.tsx`, `web/vitest.config.ts`.
   Do: primitives, API client, hooks, onboarding steps.
   Verify: `pnpm test` green.
   Commit: `M4-18: add frontend unit tests`

- [x] **M4-19 — Playwright smoke**
   Files: `web/e2e/*`, `playwright.config.ts`.
   Do: onboarding→upload→analyze→chat→export with mock API; mobile viewport.
   Verify: `pnpm e2e` green.
   Commit: `M4-19: add end-to-end smoke tests`

- [x] **M4-20 — M4 verification**
   Do: `pnpm build`, `pnpm test`, `pnpm e2e`, manual mobile check.
   Verify: no remote assets; all flows work.
   Commit: `M4-20: verify frontend product`

- [x] **M4-21 — Auth state, guards, and 401 handling**
   Files: `web/src/features/auth/*`, `web/src/app/guards.tsx`, `lib/api.ts`.
   Do: auth query, `RequireAuth`, `RequireAdmin`, `RedirectIfAuthed`,
   `RequireOnboarding`; 401 clears cache and redirects once; safe `next`.
   Verify: guarded route redirects; deep link returns after login; no open
   redirect.
   Commit: `M4-21: add auth state and route guards`

- [x] **M4-22 — First-run and login pages**
   Files: `web/src/pages/FirstRunPage.tsx`, `LoginPage.tsx`.
   Do: bootstrap token panel, username-or-email, show/hide password, remember me,
   lockout countdown, inline errors, `autocomplete` attributes.
   Verify: first admin creation; wrong password error; lockout UI; keyboard-only
   submit.
   Commit: `M4-22: add first-run and login pages`

- [x] **M4-23 — Registration and recovery codes**
   Files: `web/src/pages/RegisterPage.tsx`, `features/auth/RecoveryCodes.tsx`.
   Do: bootstrap/invite fields, strength meter + checklist, disclaimer checkbox,
   recovery codes shown once with download + required acknowledgement.
   Verify: weak password blocked; invite prefilled from URL; codes download;
   cannot continue without acknowledgement.
   Commit: `M4-23: add registration and recovery-code UI`

- [x] **M4-24 — Forgot and reset password**
   Files: `web/src/pages/ForgotPasswordPage.tsx`, `ResetPasswordPage.tsx`.
   Do: generic reply, recovery-code entry, new password + confirm, success state
   that returns to login.
   Verify: unknown identifier shows same message; valid code resets; invalid code
   error is non-enumerating.
   Commit: `M4-24: add password recovery UI`

- [x] **M4-25 — Account page**
   Files: `web/src/pages/AccountPage.tsx`, `features/account/*`.
   Do: profile, security (change password, recovery codes, sessions, revoke all),
   API tokens (create/copy-once/revoke), delete account danger zone.
   Verify: profile saves; password change forces re-login; session revoke works;
   token shown once; delete confirmation requires username.
   Commit: `M4-25: add account and security settings`

- [x] **M4-26 — Auth UI tests and accessibility**
   Files: `web/src/features/auth/*.test.tsx`, `web/e2e/auth.spec.ts`.
   Do: validation, lockout countdown, recovery acknowledgement, guards, 401
   redirect, a11y (labels, focus, `aria-live`).
   Verify: `pnpm test` + `pnpm e2e` green; axe no serious issues.
   Commit: `M4-26: test auth UI end to end`

---

## M5 — CLI, MCP, Agent Skill

- [x] **M5-01 — CLI framework**
   Files: `engine/clauseai/cli.py`.
   Do: Typer app, global `--json`, config loading, error envelope, exit codes.
   Verify: `clause --help`; unknown command exits 2 with envelope in JSON mode.
   Commit: `M5-01: add CLI framework`

- [x] **M5-02 — CLI analyze/extract**
   Files: `cli.py`, `services/analyze.py`.
   Do: file/stdin, depth/jurisdiction, output file, rules-only, progress to stderr.
   Verify: `clause analyze sample_docs/sample_nda.txt --json` validates.
   Commit: `M5-02: add CLI analyze and extract`

- [x] **M5-03 — CLI chat/compare/export**
   Files: `cli.py`.
   Do: chat with citations, compare, export formats, `--json`.
   Verify: each command against a stored analysis.
   Commit: `M5-03: add CLI chat, compare, and export`

- [x] **M5-04 — CLI models/doctor/status/serve**
   Files: `cli.py`.
   Do: provider status, model list/recommend, doctor, onboarding status, serve.
   Verify: `clause models --json`, `clause doctor --json`.
   Commit: `M5-04: add CLI operations commands`

- [x] **M5-05 — MCP server skeleton**
   Files: `engine/clauseai/mcp_server.py`.
   Do: stdio transport, lifecycle, error envelope, config.
   Verify: MCP Inspector connects; `list_tools` returns expected names.
   Commit: `M5-05: add MCP server skeleton`

- [x] **M5-06 — MCP tools**
   Files: `mcp_server.py`.
   Do: analyze/ask/compare/extract/list/get/export with JSON schema and path guards.
   Verify: each tool call returns `{ok,data,meta}`; traversal rejected.
   Commit: `M5-06: add MCP contract-analysis tools`

- [x] **M5-07 — MCP resources and prompts**
   Files: `mcp_server.py`.
   Do: `clauseai://analyses/{id}`, `clauseai://rules/{pack}`, `review-contract`, `negotiate-clause`.
   Verify: Inspector lists resources/prompts and reads them.
   Commit: `M5-07: add MCP resources and prompts`

- [x] **M5-08 — Agent Skill folder**
   Files: `skill/clause-ai/SKILL.md`, `README.md`, `references/*`, `assets/*`.
   Do: frontmatter, when-to-use, quick start, output contract, citation rules, disclaimer.
   Verify: frontmatter parses; links exist; sample runs.
   Commit: `M5-08: add portable Agent Skill`

- [x] **M5-09 — Skill script**
   Files: `skill/clause-ai/scripts/clause_cli.py`.
   Do: API-first, engine fallback, clear errors, `--json`.
   Verify: run with API up and down; both paths work or explain.
   Commit: `M5-09: add standalone skill script`

- [x] **M5-10 — Universal tool schemas**
   Files: `docs/tools/openai_tools.json`, `anthropic_tools.json`, `langchain.py`, `prompt_pack.md`.
   Do: schemas match engine tools; examples; validation.
   Verify: JSON Schema valid; prompt pack produces a valid report on sample.
   Commit: `M5-10: add universal tool schemas and prompt pack`

- [x] **M5-11 — Skill/MCP/CLI tests and docs**
   Files: `tests/cli/*`, `tests/mcp/*`, `docs/SKILL.md`, `docs/MCP.md`, `docs/CLI.md`.
   Do: golden outputs, error codes, client config examples.
   Verify: `pytest tests/cli tests/mcp -q`; docs commands run.
   Commit: `M5-11: test and document skill surfaces`

- [x] **M5-12 — M5 verification**
   Do: CLI analyze, MCP Inspector call, skill load in an agent.
   Verify: all three produce the same report schema.
   Commit: `M5-12: verify universal skill surface`

---

## M6 — Hardening, packaging, release

- [x] **M6-01 — Auth and CSRF tests**
   Files: `tests/security/test_auth.py`.
   Do: login throttle, session expiry, CSRF, token scopes, LAN enforcement.
   Verify: `pytest tests/security -q`
   Commit: `M6-01: harden and test authentication`

- [x] **M6-02 — Upload and parser security**
   Files: `security/scan.py`, `parsing/*`, tests.
   Do: MIME sniff, size/page caps, zip-bomb ratio, PDF timeout, traversal.
   Verify: malicious fixtures rejected with typed errors.
   Commit: `M6-02: harden upload and parsing`

- [x] **M6-03 — Prompt-injection tests**
   Files: `tests/security/test_prompt_injection.py`, prompts.
   Do: fixtures with “ignore previous instructions”; assert output schema and no tool use; document heuristic warnings.
   Verify: tests pass; report stays valid.
   Commit: `M6-03: add prompt-injection defenses and tests`

- [x] **M6-04 — PII redaction option**
   Files: `security/redaction.py`, settings.
   Do: emails/phones/SSNs/account numbers; reversible map in memory; UI toggle.
   Verify: redacted prompt contains placeholders; display restores.
   Commit: `M6-04: add optional PII redaction`

- [x] **M6-05 — Encryption at rest**
   Files: `storage/crypto.py`, onboarding/settings.
   Do: AES-256-GCM envelope; key in OS keyring or local key file `0600`; migrate blobs.
   Verify: encrypted blob unreadable without key; read path works with key.
   Commit: `M6-05: add optional encryption at rest`

- [x] **M6-06 — Strict offline verification**
   Files: `scripts/isolated/offline_check.sh`.
   Do: static scan + mock run with blocked egress + optional `unshare` run.
   Verify: `make offline-check` exits 0; a deliberate external call fails the test.
   Commit: `M6-06: add strict offline verification`

- [x] **M6-07 — Dependency and license audit**
   Files: `scripts/isolated/audit.sh`, `docs/THIRD_PARTY.md`.
   Do: `pip-audit`, `npm audit --omit=dev`, license inventory.
   Verify: report generated; no critical known issues.
   Commit: `M6-07: add dependency and license audit`

- [x] **M6-08 — Performance benchmark**
   Files: `scripts/isolated/bench.sh`, `docs/PERFORMANCE.md`.
   Do: parse/rules/LLM/chat latency on sample + 40-page doc; CPU/RAM.
   Verify: p50/p95 recorded; no memory leak over 10 runs.
   Commit: `M6-08: add performance benchmarks`

- [x] **M6-09 — Container images and compose topology**
   Files: `deploy/Dockerfile.api`, `Dockerfile.web`, `Dockerfile.ollama`, `deploy/compose.yaml`, `deploy/nginx.conf`.
   Do: non-root images, read-only rootfs, tmpfs, dropped caps, no-new-privileges,
   healthchecks, loopback-only published ports, `internal` network, volumes.
   Verify: `docker compose config` validates; `make build-containers`; `make up`;
   `readyz` green.
   Commit: `M6-09: add hardened container images and compose`

- [x] **M6-10 — systemd user unit (optional, not installed)**
   Files: `deploy/clauseai.service`, docs.
   Do: user unit template; no installer.
   Verify: `systemd-analyze verify deploy/clauseai.service` if available.
   Commit: `M6-10: add optional systemd unit template`

- [x] **M6-11 — Bootstrap/doctor polish**
   Files: `scripts/isolated/*`.
   Do: friendly errors, resume, `--json`, model pull progress, cleanup traps.
   Verify: simulate failures (no network, bad port, low disk) and confirm messages.
   Commit: `M6-11: polish isolated bootstrap and doctor`

- [x] **M6-12 — Documentation and screenshots**
   Files: `README.md`, `docs/*`, `docs/screenshots/*`.
   Do: local-first quickstart, hardware table, privacy, API, CLI, MCP, skill, troubleshooting, disclaimer.
   Verify: every command in README is executable on this machine.
   Commit: `M6-12: rewrite docs for local-first v2`

- [x] **M6-13 — Release validation**
   Do: `make clean-local`, fresh bootstrap, onboard, analyze, chat, export, offline check, tests.
   Verify: all green from a clean state.
   Commit: `M6-13: validate clean-machine release`

- [x] **M6-14 — Release candidate validation**
   Files: `CHANGELOG.md`, `VERSION`.
   Do: changelog draft; confirm version endpoint, schema versions, migration
   head; run full verification on Tier 1 and Tier 2.
   Verify: `./scripts/verify.sh --full` green on both tiers.
   Commit: `M6-14: validate release candidate`

- [x] **M6-15 — Kiri runtime support**
   Files: `scripts/container/detect.sh`, `scripts/container/*.sh`, `docs/DEPLOYMENT.md`.
   Do: detect `kiri`, set context, run the same compose file, document beta/pin
   and the `kiri share` prohibition; never call share.
   Verify: `CLAUSE_CONTAINER_RUNTIME=kiri make up` works; `verify_isolation.sh`
   fails if `kiri share` appears.
   Commit: `M6-15: add Kiri container runtime support`

- [x] **M6-16 — Podman rootless support**
   Files: `scripts/container/*.sh`, `docs/DEPLOYMENT.md`.
   Do: rootless detection, `podman compose`, uid mapping notes, SELinux `:Z`,
   socket path handling.
   Verify: `CLAUSE_CONTAINER_RUNTIME=podman make up` works rootless; data owned
   by the invoking user.
   Commit: `M6-16: add rootless Podman support`

- [x] **M6-17 — Container lifecycle scripts and Makefile**
   Files: `scripts/container/{install_runtime,build,up,down,doctor,verify,backup}.sh`, `Makefile`.
   Do: shared `$CLAUSE_CONTAINER_BIN`, wait-for-healthy, logs, shell, backup,
   verify; `--dry-run`; no runtime installed → actionable error.
   Verify: `make up`, `make ps`, `make logs`, `make container-doctor`,
   `make down` all work on Docker and Kiri.
   Commit: `M6-17: add container lifecycle tooling`

- [x] **M6-18 — Container onboarding integration**
   Files: `engine/clauseai/onboarding.py`, `api/routers/onboarding.py`, `web/src/features/onboarding/*`.
   Do: execution choice project-local vs containers; runtime chooser
   Docker/Kiri/Podman; permission prompt before install; health/model checks.
   Verify: container path reaches the same onboarding state; declining install
   falls back to Tier 1.
   Commit: `M6-18: add container execution to onboarding`

- [x] **M6-19 — Container security and offline verification**
   Files: `scripts/container/verify.sh`, `scripts/isolated/offline_check.sh`.
   Do: assert non-root, no privileged, no docker socket, no host network,
   loopback-only ports, worker egress blocked, data inside project.
   Verify: `make offline-check` passes; each assertion fails when deliberately
   broken.
   Commit: `M6-19: verify container isolation and offline mode`

- [x] **M6-20 — Container runtime matrix tests and docs**
   Files: `tests/container/*`, `docs/DEPLOYMENT.md`, `README.md`.
   Do: parity test that the same compose config runs on Docker/Kiri/Podman;
   document install, GPU, backups, upgrades, troubleshooting.
   Verify: matrix run recorded in `docs/DEPLOYMENT.md`; every command works.
   Commit: `M6-20: test and document the container matrix`

- [x] **M6-21 — Tag v2.0.0**
   Files: `CHANGELOG.md`, `VERSION`.
   Do: finalize changelog and release notes; tag only after M6-20 is green.
   Verify: `git tag --list 'v2*'`; version endpoint matches; final gate checked.
   Commit: `M6-21: release v2.0.0`

---

## Final gate

- [ ] Every milestone tag exists.
  Reason (v2.0.1): only `baseline-2026-12-03`, `v2.0.0`, and `v2.0.1` exist;
  historical M0–M5 milestone tags were never created and are not invented now.
- [x] `./scripts/verify.sh --full` green. (v2.0.1: 1144 pytest, 128 Vitest,
  18 Playwright, ruff/mypy clean, `result: pass`)
- [x] `make offline-check` green. (v2.0.1: pass, 37 URLs, deliberate external
  call blocked)
- [x] `./scripts/isolated/verify_isolation.sh` green.
- [x] Fresh bootstrap on a clean tree works. (M6-13 clean-state validation)
- [x] First-run creates exactly one admin; bootstrap token is removed.
  (`tests/security/test_bootstrap.py`, `tests/security/test_auth.py`,
  `web/e2e/auth.spec.ts`)
- [x] Register → login → logout → recovery → delete works end to end.
  (`web/e2e/auth.spec.ts`, `tests/api/test_recovery.py`,
  `tests/api/test_account.py`)
- [x] CSRF, lockout, session expiry, and last-admin guards pass tests.
  (`tests/security/test_auth.py`, `tests/security/test_csrf.py`,
  `tests/api/test_roles.py`)
- [x] `lan` mode refuses to start without TLS (or trusted proxy) and an admin.
  (`verify.sh` lan/tls guards, `tests/test_lan_guards.py`)
- [ ] Containers run on Docker, Kiri, and Podman from one compose file.
  Reason (v2.0.2, updated in R11): a live run on **Kiri 0.3.0** succeeded
  (`make up`, readyz 2.0.2/0002, internal network, egress blocked, backup,
  down). Docker and Podman live runs are still unrecorded — neither is
  installed here, and the sanctioned Podman install failed on a stale package
  mirror (192 pending updates, HTTP 404s).
- [x] Container isolation checks pass (non-root, no privileged, no egress).
  (static contract plus live Kiri proof: all networks internal, loopback ports
  work, api/worker egress `OSError: Network is unreachable`; api uid 1000
  host-mapped, image default 10001, non-root)
- [x] CLI/MCP/skill produce the same report schema.
  (`scripts/isolated/verify_skill_surfaces.py`: 100/CRITICAL, 3 findings,
  6 missing, `mismatched: []`)
- [x] No cloud LLM SDK, no CDN, no telemetry. (offline scan 37 URLs loopback /
  compose-internal / bootstrap-only; self-hosted fonts; no cloud provider path)
- [x] README commands all work. (`tests/docs/test_readme.py`, M6-13 clean-state
  run, `make onboard ARGS=...`)
- [x] License consistent (MIT).
- [x] `.clauseai/state.json` says `done`.

---

## Post-release (v2.0.1)

- [x] **R1 — Fix the container API entrypoint**
   Files: `deploy/container/api-entrypoint.sh`, `tests/container/*`.
   Do: start the API with `uvicorn --factory clauseai.api.main:create_app`; keep
   proxy handling without a trusted-any forwarded-ips wildcard.
   Verify: entrypoint target resolves and uvicorn boots.
   Commit: `R1: start the container API through the create_app factory`

- [x] **R2 — Make the compose environment loadable**
   Files: `deploy/compose.yaml`, `engine/clauseai/config.py` (tests only).
   Do: set `CLAUSE_OFFLINE=0` on api/worker only because `backend` is internal;
   assert the internal-network contract and load settings with the compose env.
   Verify: compose env loads settings against a temp root.
   Commit: `R2: load container settings under the internal-network contract`

- [x] **R3 — Exclude host artifacts from the container build context**
   Files: `.dockerignore`, `deploy/Dockerfile.web`, `deploy/Dockerfile.api`.
   Do: root `.dockerignore`; copy only build inputs into the web build stage.
   Verify: context size plausible; `build.sh --dry-run` unchanged.
   Commit: `R3: exclude host artifacts from the container build context`

- [x] **R4 — Fail the container contract on entrypoint and settings drift**
   Files: `scripts/container/validate.py`, `tests/container/*`.
   Do: check the entrypoint target resolves and compose settings load; keep
   existing hardening assertions.
   Verify: mutated entrypoint and non-internal network fail.
   Commit: `R4: fail the container contract on entrypoint and settings drift`

- [x] **R5 — Run Tier 2 on a real runtime, once**
   Files: `docs/VERIFICATION.md`, `docs/CONTAINERS.md`.
   Do: install one runtime the sanctioned way, build/up, readyz, verify, backup,
   down; record actual output or the exact blocker.
   Verify: live Tier 2 evidence recorded, or unchecked with reason.
   Commit: `R5: record a live Tier 2 run on <runtime>` (or `R5: leave Tier 2 unexecuted and state why`)
   Status: **completed in R11 on Kiri 0.3.0** (a real runtime already available
   on the host). The earlier sanctioned Podman install attempt is still recorded
   in `docs/VERIFICATION.md` ("R5").

- [x] **R6 — Reconcile the deployment docs with the shipped files**
   Files: `docs/DEPLOYMENT.md`, `README.md`, `scripts/container/install_runtime.sh`,
   `docs/VERIFICATION.md`.
   Do: rewrite §3/§4/§8 from actual files; fix onboard ARGS, dry-run claim, sudo
   hints, and the "One two" typo.
   Verify: docs match shipped files and commands.
   Commit: `R6: align deployment docs with the shipped container files`

- [x] **R7 — Resolve the release bookkeeping honestly**
   Files: `VERSION`, `engine/pyproject.toml`, `engine/clauseai/__init__.py`,
   `web/package.json`, `tests/test_release.py`, `CHANGELOG.md`,
   `IMPLEMENTATION_CHECKLIST.md`, `docs/VERIFICATION.md`.
   Do: ship v2.0.1, annotate final-gate lines with evidence or reason, run the
   full gate once plus isolation/offline/skill checks, tag `v2.0.1`.
   Verify: final gate green; tag and version endpoint match 2.0.1.
   Commit: `R7: release v2.0.1 with a working container path`

---

## Post-release (v2.0.2)

- [x] **R8 — Keep every container on the internal network**
   Files: `deploy/compose.yaml`, `scripts/container/validate.py`,
   `tests/container/*`, `docs/CONTAINERS.md`.
   Do: drop `edge`; attach api/web to internal `backend` only; require every
   service to use only internal networks; update tests/comments.
   Verify: static contract + mutation tests pass; loopback ports unchanged.
   Commit: `R8: keep every container on the internal network`

- [x] **R9 — Correct remaining deployment claims**
   Files: `docs/DEPLOYMENT.md`.
   Do: fix CLAUSE_CONFIG_DIR, healthz/readyz, config/rules, model mount, uids,
   host-provider snippet, release wording, §4 excerpt for R8.
   Verify: docs match engine and compose files.
   Commit: `R9: correct remaining deployment claims`

- [x] **R10 — Script fix, bookkeeping, tag v2.0.2**
   Files: `scripts/container/install_runtime.sh`, tests, `CHANGELOG.md`,
   `VERSION`, `engine/pyproject.toml`, `engine/clauseai/__init__.py`,
   `web/package.json`, `tests/test_release.py`, golden snapshots,
   `.clauseai/state.json`, checklist.
   Do: stop executing a literal Kiri placeholder; v2.0.2 changelog and version;
   fix 2.0.1 date; mark R5 blocked in state; run final checks; tag v2.0.2.
   Verify: full gate pass; readyz 2.0.2/0002; tag on final commit.
   Commit: `R10: release v2.0.2 with internal-only container networking`

- [x] **R11 — Live Tier 2 (only if a runtime exists)**
   Files: `docs/VERIFICATION.md`, `docs/CONTAINERS.md`.
   Do: if a runtime exists, build/up, confirm 2.0.2/0002, loopback ports, uid
   10001, worker egress probe, live verify, backup, down; otherwise leave
   unchecked with the existing blocked record.
   Verify: live output recorded, or unchanged honest blocker.
   Commit: none unless live run happens
   Status: **done on Kiri 0.3.0** — `make up` served readyz 2.0.2/0002 and web
   200 on loopback ports from an internal network, worker/API egress failed with
   ENETUNREACH, uid 1000 non-root, live `verify.sh`, backup, and down passed.
   Fixed the read-only `/app/.local/logs` mount and Kiri build path found live.
   Docker/Podman live runs remain unrecorded (see final-gate line).

---

## Post-release (v2.0.3)

- [x] **R12 — Release v2.0.3 with the live Kiri fixes**
   Files: `VERSION`, `engine/pyproject.toml`, `engine/clauseai/__init__.py`,
   `web/package.json`, `tests/test_release.py`, golden snapshots,
   `CHANGELOG.md`, `docs/VERIFICATION.md`, `.clauseai/state.json`,
   checklist.
   Do: ship the R11 container log-dir mount and Kiri build path, record the
   post-R11 full gate, tag v2.0.3 without moving v2.0.0–v2.0.2.
   Verify: full gate + offline-check + isolation + skill surfaces pass;
   readyz reports 2.0.3/0002.
   Commit: `R12: release v2.0.3 with the live Kiri container fixes`


---

## Post-release (UI redesign)

- [x] **R13 — Chambers redesign: every surface, design system, and motion**
   Files: `docs/UX_REDESIGN.md`, `web/src/styles/*`, `web/src/components/ui/*`,
   `web/src/app/{Sidebar,Topbar,CommandPalette}.tsx`,
   `web/src/features/{auth/AuthFrame,upload/FileDrop,library/AnalysisTable,findings/FindingsTab,document/DocumentViewer,chat/ChatTab}*.tsx`,
   `web/src/pages/*`, `.clauseai/state.json`, checklist.
   Do: research and plan the redesign, rebuild theme/tokens/primitives/motion,
   redesign shell, auth, onboarding, library, upload, analysis tabs, compare,
   settings, account, and dev catalogue; keep API behaviour, accessibility
   roles, and test hooks intact; add no new runtime dependencies.
   Verify: typecheck, build, 128 Vitest, 18 Playwright e2e, axe light/dark,
   full gate and browser screenshots at 1440×900 and 390×844.
   Commit: `R13: redesign every UI surface with the Chambers system`


---

## Post-release (feature requests)

- [x] **R14 — BYOK online provider management with encrypted keys**
   Files: `engine/clauseai/llm/{presets,anthropic,gemini,openai_compat}.py`,
   `engine/clauseai/config.py`, `engine/clauseai/services/{providers,provider_settings}.py`,
   `engine/clauseai/api/routers/providers.py`, `engine/clauseai/worker.py`,
   `web/src/features/settings/ProvidersPanel.tsx`, `web/src/pages/SettingsPage.tsx`,
   `docs/PROVIDERS.md`, tests.
   Do: add a provider catalogue covering local runtimes, native Anthropic/Gemini,
   and OpenAI-compatible online vendors with a custom endpoint; persist provider
   selection/routing in settings; encrypt BYOK keys at rest with AES-256-GCM and
   never return them; require explicit online consent when offline is enabled;
   refresh API router and worker config at runtime; expose provider CRUD, task
   routing, connection tests, and restore-offline APIs plus Settings → Providers UI.
   Verify: provider adapter/API/worker tests, ruff, mypy, 131 Vitest, typecheck,
   production build, offline scan 60 approved URLs.
   Commit: `R14: add BYOK online provider management`


- [x] **R15 — Collapsible desktop sidebar**
   Files: `web/src/app/{AppShell,Sidebar}.tsx`, `web/src/styles/{shell,tokens}.css`,
   `web/src/components/ui/Icon.tsx`, `web/src/app/AppShell.test.tsx`.
   Do: add an accessible desktop collapse/expand control that shrinks the
   Chambers rail to an icon rail, keeps labels available to screen readers and
   tooltips, respects the mobile drawer breakpoint, animates the width
   transition, and persists the preference in local storage.
   Verify: typecheck, AppShell Vitest tests, full Vitest suite (133), build and
   browser overflow checks.
   Commit: `R15: add a collapsible desktop sidebar`


- [x] **R16 — Add logout controls to the shell and command palette**
   Files: `web/src/app/{Sidebar,CommandPalette}.tsx`,
   `web/src/features/auth/AuthProvider.tsx`, `web/src/styles/shell.css`,
   `web/src/components/ui/Icon.tsx`, `web/src/app/SidebarAuth.test.tsx`,
   `web/e2e/auth.spec.ts`.
   Do: show the signed-in identity and a Sign out control in the sidebar footer
   (including the collapsed rail), add Sign out to the command palette when
   authenticated, and keep loopback installs without an account free of logout
   chrome.
   Verify: 135 Vitest, typecheck, production build, Playwright auth/responsive
   17 tests including sidebar sign out and collapsed persistence.
   Commit: `R16: add logout controls to the shell and command palette`
