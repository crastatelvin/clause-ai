# Execution Protocol — Model-Independent, Resumable Work

> Requirement: **if the OpenCode model changes, the work must be the same.**
> This document makes the repository, not the chat, the source of truth.

---

## 1. Why this exists

Coding-agent sessions can change model, run out of context, or restart. If the
plan lives only in a conversation, the next model may re-interpret, skip, or
redo work. ClauseAI avoids that by storing:

- **What** to build → `PLAN_LOCAL_FIRST.md`
- **How** to build it → `docs/IMPLEMENTATION_PLAN.md`
- **In what order** → `IMPLEMENTATION_CHECKLIST.md`
- **Where we are** → `.clauseai/state.json`
- **Whether it works** → tests + `scripts/verify.sh`
- **Why decisions were made** → `docs/DECISIONS.md`

Any model that can read files and run commands can continue identically.

---

## 2. State file

`.clauseai/state.json` (committed; updated after every checklist item):

```json
{
  "schema_version": 1,
  "project": "clause-ai",
  "branch": "local-first",
  "milestone": "M1",
  "item": "M1-07",
  "status": "in_progress",
  "last_commit": "abc1234",
  "updated_at": "2026-12-03T10:30:00Z",
  "completed_items": ["M0-01", "M0-02"],
  "blocked": [
    { "item": "M1-08", "reason": "Ollama tarball checksum mismatch", "since": "..." }
  ],
  "notes": "Using .local/bin/uv 0.x; provider port 11435."
}
```

Rules:

- `status`: `not_started | in_progress | blocked | done`.
- Exactly **one** item is `in_progress` at a time.
- `completed_items` is append-only.
- Update state in the same commit as the item’s code.
- Never mark an item done without its verification command passing.
- `scripts/status.sh` prints the next unchecked item and any blockers.
- `scripts/verify.sh` runs the fast checks relevant to the current milestone.

---

## 3. Resume algorithm (for any model/session)

```
1. Read .clauseai/state.json
2. Read IMPLEMENTATION_CHECKLIST.md — find the first unchecked item
3. Read docs/IMPLEMENTATION_PLAN.md for that item’s interfaces
4. Run: git status --short && git log -5 --oneline
5. Run: ./scripts/verify.sh --fast
6. If the working tree has uncommitted changes:
     - inspect the diff
     - if it matches the in-progress item, finish/verify it
     - if unrelated, commit or stash with a clear message
7. Do the item. Keep the diff scoped to its stated files.
8. Run the item’s acceptance command.
9. Update .clauseai/state.json and check the box in the checklist.
10. Commit with the item id as the prefix.
11. Move to the next unchecked item.
```

No model-specific memory is required. If a previous model left a partial change,
the diff + checklist + tests determine what to do next.

---

## 4. Commit discipline

- One checklist item per commit.
- Commit message: `M1-07: add Ollama provider`.
- No drive-by refactors inside an item; if needed, add a new item.
- Milestone tags: `m0-baseline`, `m1-local-llm`, `m2-backend`, etc.
- `git status` must be clean before starting a new item unless the item is
  explicitly a continuation.
- If a commit is wrong, revert with a new commit; do not rewrite shared history.

---

## 5. Invariants (do not change without an ADR)

Changing any of these requires a new entry in `docs/DECISIONS.md` and approval:

1. **No cloud LLM dependency at runtime.** Providers are local or mock.
2. **Provider abstraction.** Business code never imports a vendor SDK.
3. **Schema-first reports.** `Report.schema_version` is versioned; changes are
   additive or bump the version with a migration.
4. **CLI JSON envelope** is stable: `{ok, data, meta}` / `{ok, error}`.
5. **API versioning.** Breaking changes go to `/api/v2`; `/api/v1` stays.
6. **DB migrations are append-only.** Never edit a shipped migration.
7. **Isolated paths.** No runtime writes outside the project tree.
8. **Offline default.** `CLAUSE_OFFLINE=1`; no telemetry/CDN.
9. **Deterministic core.** Rules/scoring are testable without a model.
10. **Model independence.** Any supported local model can be swapped by config;
    tests use `MockProvider`.
11. **No document text in logs.**
12. **Not legal advice.** Disclaimer is present in UI and exports.
13. **Server-side auth.** Permissions are enforced in the service layer; the UI
    never decides access. Sessions, CSRF, and recovery codes are hashed at rest.
14. **One container contract.** Docker, Kiri, and Podman run the same
    `deploy/compose.yaml`; no runtime-specific application code.
15. **Loopback by default.** Containers publish only on `127.0.0.1`; the
    worker/Ollama network has no egress.

---

## 6. Definition of done for one item

An item is done only when all are true:

- [ ] The stated files exist/changed as described.
- [ ] The acceptance command passes.
- [ ] Relevant unit/integration tests pass.
- [ ] Lint/type checks pass for touched code.
- [ ] No new external network dependency.
- [ ] Docs updated if behavior/config/API changed.
- [ ] `.clauseai/state.json` updated.
- [ ] Checklist box checked.
- [ ] One scoped commit exists.

If an item cannot be completed, mark it `blocked` with a concrete reason and
move to the next unblocked item. Do not silently skip.

---

## 7. Model independence of the application

This is separate from the coding model, and equally important.

### 7.1 Runtime model independence

- All LLM access goes through `LLMProvider` / `EmbeddingProvider`.
- Supported: Ollama, any OpenAI-compatible local server, mock.
- Model choice is configuration (`models.yaml` + DB overrides), never code.
- Prompts are schema-first and versioned; no model-specific branches.
- Output is validated against Pydantic schemas; malformed output is repaired or
  gracefully degraded.
- `MockProvider` tests assert behavior without any model installed.
- The eval harness compares models on the same dataset, so switching models is
  a measured decision, not a guess.

### 7.2 Build-time model independence

- The checklist is ordered and atomic; any model can execute it.
- Every acceptance check is a command, not a judgment call.
- The state file makes progress explicit.
- Decisions are written in `docs/DECISIONS.md`.
- No step depends on a specific model’s context window, tool-calling style, or
  prior conversation.
- Scripts are idempotent and fail with actionable messages.

### 7.3 If the app’s model changes

1. Update `models.yaml` (provider/model) or Settings.
2. Run `clause eval --model <new>` against the fixture set.
3. Compare JSON validity, risk F1, citation accuracy, and latency.
4. Keep the previous model as a fallback if metrics regress.
5. No code change is required.

### 7.4 If the coding model/session changes

1. Run `./scripts/status.sh`.
2. Run `./scripts/verify.sh --fast`.
3. Resume at the first unchecked item using the resume algorithm.
4. Do not re-plan from scratch; the plan is in the repo.
5. If a decision is ambiguous, record it in `docs/DECISIONS.md` and proceed with
   the stated default rather than inventing a new direction.

---

## 8. Verification commands

These are created in M0 and used throughout:

```bash
./scripts/status.sh              # next item + blockers
./scripts/verify.sh --fast       # lint + type + unit tests (no model)
./scripts/verify.sh --full       # all tests + build + isolation checks
./scripts/verify.sh --offline    # strict no-egress run
./scripts/isolated/doctor.sh     # environment/provider/data health
```

`verify.sh --fast` must pass before every commit. `--full` must pass at each
milestone tag. `--offline` must pass before release.

---

## 9. Checklist hygiene

- The checklist is the only ordered task list. Do not create side lists in chat.
- If a new task appears, add it with the next free id in the current milestone.
- If a task becomes unnecessary, mark it `[~]` and note why; do not delete it
  (history matters for resuming).
- Keep items small enough to finish and verify in one sitting.
- Prefer a failing test as the entry point for each item.

---

## 10. Handoff prompt (works with any model)

When starting a new session, use this verbatim:

```text
You are continuing the ClauseAI local-first build. Do not re-plan.

1. Read .clauseai/state.json.
2. Read IMPLEMENTATION_CHECKLIST.md and find the first unchecked item.
3. Read docs/IMPLEMENTATION_PLAN.md for that item.
4. Run ./scripts/status.sh and ./scripts/verify.sh --fast.
5. Complete exactly one checklist item, run its acceptance command, update
   .clauseai/state.json, check the box, and commit as "<ITEM-ID>: <summary>".
6. Do not change invariants in docs/EXECUTION_PROTOCOL.md without an ADR.
7. Report: item id, files changed, verification output, next item.
```
