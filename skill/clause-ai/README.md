# ClauseAI skill

A portable Agent Skill for local contract review. The skill teaches an agent
when to reach for ClauseAI, how to call it, and how to cite the result. The
engine does the work; nothing in this folder talks to a cloud service.

## Install

Copy or symlink this folder into the skill directory your agent reads:

```bash
# Claude Code / compatible skills directory
ln -s "$PWD/skill/clause-ai" ~/.claude/skills/clause-ai

# or copy it
cp -R skill/clause-ai ~/.claude/skills/
```

Other agents that support folder skills can point at `SKILL.md` directly.

## Requirements

- Python 3.12 and the ClauseAI engine (`pip install -e engine` or the project
  `.venv`), **or** a running local API at `http://127.0.0.1:8000`.
- For model-assisted analysis, a local Ollama with the configured models. The
  rules-only path needs no model.

The wrapper `scripts/clause_cli.py` tries the local API first, then the engine
in-process, and explains when neither is available.

## Use

```bash
python scripts/clause_cli.py analyze assets/sample-nda.txt --json
python scripts/clause_cli.py analyze contract.docx --jurisdiction uk --rules-only --json
```

Every command supports `--json`; see `SKILL.md` for the envelope, exit codes,
citation rules, and the untrusted-document policy.

## Contents

| Path | Purpose |
| --- | --- |
| `SKILL.md` | frontmatter and the agent instructions |
| `references/risk-taxonomy.md` | dimensions, severities, score bands |
| `references/output-schema.md` | the report contract and guarantees |
| `assets/sample-nda.txt` | a document for the smoke test |
| `scripts/clause_cli.py` | API-first wrapper with an engine fallback |

## Limits

Informational analysis, not legal advice. One document per analysis (use
`compare` for two versions). Scanned PDFs without a text layer cannot be read.
