# Agent Skill surfaces

ClauseAI ships one engine behind four surfaces. Pick the one the host supports;
all four return the same report schema.

| Surface | Use when |
| --- | --- |
| Agent Skill (`skill/clause-ai/`) | the agent supports folder skills (Claude Code and compatible) |
| MCP server (`clauseai-mcp`) | the client speaks MCP over stdio |
| CLI (`clause`) | a shell, a script, or a subprocess-only host |
| HTTP API (`/api/v1`) | a long-running app or the web UI |

## Install the skill

```bash
ln -s "$PWD/skill/clause-ai" ~/.claude/skills/clause-ai
# or
cp -R skill/clause-ai ~/.claude/skills/
```

The folder carries the frontmatter, the wrapper, references, and a sample
contract. Other hosts can point at `skill/clause-ai/SKILL.md` directly.

## Wrapper behaviour

`skill/clause-ai/scripts/clause_cli.py` prefers the local API:

1. It checks `http://127.0.0.1:8000/api/v1/healthz` (override with
   `--api-url` or `CLAUSE_API_URL`).
2. If the API is up, it uploads the document, creates an analysis, and polls.
   If the API has no worker consuming the queue, it falls back after eight
   seconds instead of waiting forever.
3. If the API is down, or `--no-api` is passed, it imports `clauseai` and runs
   the pipeline in-process.
4. If the engine is not importable, it prints one actionable error and exits 2.

```bash
python skill/clause-ai/scripts/clause_cli.py analyze skill/clause-ai/assets/sample-nda.txt --json
python skill/clause-ai/scripts/clause_cli.py analyze contract.pdf --rules-only --jurisdiction uk --json
python skill/clause-ai/scripts/clause_cli.py export --report report.json --format md --output review.md
```

`CLAUSE_API_TOKEN` is sent as a bearer token when set. Every command supports
`--json` and the same exit codes as the CLI.

## What the agent is told

`SKILL.md` covers when to use the skill, the output contract, citation rules
(cite `c4`, never invent ids), the rule that document text is untrusted data,
and the disclaimer. `references/` carries the taxonomy and the full report
schema; `assets/sample-nda.txt` is a self-contained test document.

## Verify the skill

```bash
.venv/bin/pytest tests/cli/test_skill_script.py tests/test_skill.py -q
python skill/clause-ai/scripts/clause_cli.py analyze skill/clause-ai/assets/sample-nda.txt --rules-only --json
```

See `docs/CLI.md` and `docs/MCP.md` for the other surfaces.

See also: the [CLI](CLI.md) and the [MCP server](MCP.md).
