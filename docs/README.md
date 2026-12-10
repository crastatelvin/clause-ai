# ClauseAI Documentation Index

Read in this order when starting or resuming work.

## Core planning set (exists now)

| Document | Purpose |
|---|---|
| [`../PLAN_LOCAL_FIRST.md`](../PLAN_LOCAL_FIRST.md) | Product vision, audit, target architecture, workstreams, roadmap |
| [`IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) | Code-level design: schemas, providers, pipelines, DB, API, frontend, CLI, MCP |
| [`../IMPLEMENTATION_CHECKLIST.md`](../IMPLEMENTATION_CHECKLIST.md) | Ordered, atomic tasks with acceptance commands and commit ids |
| [`ISOLATED_SETUP.md`](./ISOLATED_SETUP.md) | Project-local toolchain, Tier 2 containers, no system-wide installs, offline checks |
| [`DEPLOYMENT.md`](./DEPLOYMENT.md) | Hardened images, Compose topology, Docker / Kiri / rootless Podman |
| [`AUTH.md`](./AUTH.md) | Full account system: bootstrap, register, login, sessions, CSRF, recovery, roles |
| [`ONBOARDING.md`](./ONBOARDING.md) | CLI and web first-run setup, state, API, edge cases |
| [`EXECUTION_PROTOCOL.md`](./EXECUTION_PROTOCOL.md) | Resume protocol, state file, invariants, model-independence contract |
| [`DECISIONS.md`](./DECISIONS.md) | ADR log: license, auth, containers, model abstraction, persistence, frontend |

## Planned milestone docs (created by the checklist)

These are referenced by the plan but intentionally do not exist yet; each is
created in the milestone that owns it. Do not treat a missing file as an error
while executing an earlier milestone.

| Planned document | Owner | Purpose |
|---|---|---|
| `docs/LOCAL_MODELS.md` | M1 | Runtime matrix, model profiles, hardware guidance, commands |
| `docs/RULES.md` | M3 | Rule-pack schema, dimensions, missing protections, scoring |
| `docs/SECURITY.md` | M6 | Threat model, upload guards, prompt injection, egress (auth detail lives in `AUTH.md`) |
| `docs/API.md` | M2 | API v1 reference and examples |
| `docs/CLI.md` | M5 | `clause` commands, JSON envelope, exit codes |
| `docs/MCP.md` | M5 | MCP tools, resources, prompts, client configs |
| `docs/SKILL.md` | M5 | Agent Skill folder, install, usage, output contract |
| `docs/EVALUATION.md` | M3 | Eval dataset, metrics, model comparison results |
| `docs/VERIFICATION.md` | M3 | End-to-end evidence for the risk engine, retrieval, and chat |
| `docs/PERFORMANCE.md` | M6 | Benchmarks on this hardware |
| `docs/TROUBLESHOOTING.md` | M6 | Common failures and fixes |
| `docs/THIRD_PARTY.md` | M6 | Dependency and license inventory |

> The checklist is the schedule. If a link is planned but missing, continue with
> the current milestone; the owning item creates it.
