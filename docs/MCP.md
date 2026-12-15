# ClauseAI MCP server

`clauseai-mcp` exposes the engine to any MCP client over stdio. It is the same
pipeline as the CLI and the API: same rule pack, same report schema, same
envelopes. Documents never leave the machine.

## Install and run

The MCP extra is optional, so the base install stays small:

```bash
pip install -e "engine[mcp]"
clauseai-mcp --root /path/to/clause-ai
```

`--root` selects the project that holds `config/`; `CLAUSE_ROOT` does the same
without a flag. Only stdio is implemented.

## Prepare the database

The tools that store or read analyses need the engine schema. Migrate once per
install and after every upgrade:

```bash
.venv/bin/alembic -c engine/alembic.ini upgrade head
```

Run it from the project root. Without it, `analyze`, `list`, `get`, `ask`,
`compare`, and `export` return a typed `database_not_migrated` error naming that
command; nothing SQL leaks through.

## Client configuration

Claude Desktop style:

```json
{
  "mcpServers": {
    "clauseai": {
      "command": "/path/to/clause-ai/.venv/bin/clauseai-mcp",
      "args": ["--root", "/path/to/clause-ai"],
      "env": { "CLAUSE_ROOT": "/path/to/clause-ai" }
    }
  }
}
```

Any stdio client works the same way: run the command, speak JSON-RPC on
stdin/stdout, and keep logs on stderr.

MCP Inspector:

```bash
npx @modelcontextprotocol/inspector .venv/bin/clauseai-mcp --root "$PWD"
```

## Envelopes

Every tool returns the CLI envelope instead of raising:

```json
{"ok": true, "data": {}, "meta": {"version": "2.0.0"}}
{"ok": false, "error": {"code": "not_found", "message": "..."}, "meta": {}}
```

`health` never touches a model. A missing configuration still starts the
transport; tool calls then return `config_error`.

## Tools

| Tool | Arguments | Returns |
| --- | --- | --- |
| `health` | none | version, root, data dir, database presence |
| `analyze` | `path` or `text`, `filename`, `depth`, `jurisdiction`, `use_llm` | stored report and its id |
| `extract` | `path` or `text`, `filename`, `include_text` | document, sections, clauses |
| `list` | `limit` (1-200), `status` | analysis records, newest first |
| `get` | `analysis_id` | the stored report |
| `ask` | `analysis_id`, `question` | answer; citations read from the text and validated |
| `compare` | `left`, `right` analysis ids | clause/risk/missing/score deltas |
| `export` | `analysis_id`, `format`, `output` | written file path and byte count |

`analyze` persists the document and report so `get`, `ask`, `compare`, and
`export` can use the returned id. `ask` is a full-context turn: citations are
resolved from the answer text and unknown ids are dropped, and `not_found` stays
false because there is no retrieval step to ground it.

## Path guards

Reads and writes are confined to the project root:

- `..` and symlinks are resolved before use;
- a path outside the root returns `invalid_input`;
- export defaults to `data/exports/` and validates `output` the same way.

This keeps a tool call from becoming an arbitrary local file read or write.

## Resources

| URI | Contents |
| --- | --- |
| `clauseai://analyses/{analysis_id}` | the stored report as a JSON envelope |
| `clauseai://rules/{pack}` | rules, protections, digest for a jurisdiction |

An unknown pack returns an error envelope listing the available jurisdictions.

## Prompts

| Prompt | Arguments | Purpose |
| --- | --- | --- |
| `review-contract` | `path` (optional), `focus` (optional) | end-to-end review instructions, optionally with a document excerpt |
| `negotiate-clause` | `analysis_id`, `clause_id` | redline and fallback instructions grounded in one clause |

Both tell the model to cite clause ids and to state that the result is
informational analysis, not legal advice.

## Testing without Inspector

```bash
.venv/bin/pytest tests/mcp -q
```

The tests drive the real server through the SDK memory client: tool listing,
`analyze`/`get`/`list`, traversal rejection, export, resources, prompts, and
schema consistency with `docs/tools/*.json`.

See also: the [CLI](CLI.md) and the [Agent Skill](SKILL.md).
