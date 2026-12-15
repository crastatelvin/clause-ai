# `clause` — command line

`clause` is the same engine the API uses, with no server required. It reads a
document, runs the rule pack, optionally adds a local model, and writes a report.
Nothing is sent off the machine.

Installed as a console script by `pip install -e engine`, or run from a checkout
as `python -m clauseai.cli`.

## Output contract

Every command has two dialects:

- **human** - the answer on stdout, progress on stderr;
- **machine** - `--json` prints one envelope on stdout and nothing else.

```json
{"ok": true, "data": {}, "meta": {"command": "analyze", "version": "2.0.0"}}
{"ok": false, "error": {"code": "usage_error", "message": "..."}, "meta": {}}
```

`--json` is accepted before or after the command. Progress always goes to
stderr, so `clause analyze x --json | jq` is safe.

| Exit | Meaning |
| --- | --- |
| 0 | success |
| 1 | runtime failure (provider, disk, internal) |
| 2 | usage or configuration error (bad flag, unknown command, missing file) |

## Commands

| Command | What it does |
| --- | --- |
| `analyze` | parse, score, and optionally model one document |
| `extract` | show sections and clauses without rules |
| `chat` | ask one grounded question about a stored report |
| `compare` | diff two stored reports |
| `export` | render a report as json, md, pdf, or docx |
| `eval` | score the engine against the annotated dataset |
| `models` | providers, installed models, recommendations |
| `doctor` | local diagnostics |
| `encrypt-blobs` | encrypt stored blobs in place |
| `status` | onboarding progress and data paths |
| `serve` | run the API with uvicorn |
| `version` | print the engine version |

### analyze

```bash
clause analyze contract.pdf
clause analyze contract.pdf --jurisdiction us-generic --depth deep --output report.json
clause analyze contract.txt --rules-only --quiet --json
cat contract.txt | clause analyze - --rules-only --json
```

Flags: `--depth fast|balanced|deep`, `--jurisdiction <pack>`, `--rules-only`,
`--model <id>`, `--output <file>`, `--quiet`, `--json`, `--root <dir>`.

A `-` source reads bytes from stdin and detects PDF, DOCX, or UTF-8 text from
the magic bytes; other binary is refused with a usage error instead of being
misread as text. `--output` writes the full report; the JSON envelope always
includes `data.report` either way. Rules-only is instant; a 7B
model on CPU takes roughly 90-140 seconds.

### extract

```bash
clause extract contract.pdf --text --json
```

Returns the parsed document, sections, clauses, and (with `--text`) the
normalized text. No rules or score.

### chat

```bash
clause analyze contract.pdf --output report.json
clause chat --report report.json "Which clauses should we negotiate first?"
```

Citations are read from the answer text and kept only when they name a clause
that exists in the report; a fabricated id is dropped. This is a full-context turn,
not a retrieval turn, so `not_found` is always false here: an answer that cites
nothing is unsupported, not "not found". In tests or without a model, `--mock`
uses the deterministic mock provider.

### compare

```bash
clause compare before.json after.json --json
clause compare before.json after.json --output diff.json
```

Reports changes in clauses, risks, missing protections, and the score delta.

### export

```bash
clause export --report report.json --format md --output review.md
clause export --report report.json --format pdf
```

Formats: `json`, `md`, `pdf`, `docx`. Without `--output` the file is written
next to the working directory using the report's filename.

### Operations

```bash
clause models --json
clause models --health
clause doctor --offline --json
clause doctor --strict
clause status --json
clause serve --host 127.0.0.1 --port 8000
clause encrypt-blobs --json
```

`doctor --strict` exits 1 when any check fails and the JSON envelope becomes
`{"ok": false, "error": {"code": "doctor_failed"}, "data": {"checks": [...]}}`;
without it, diagnostics always exit 0 and `ok` means the run completed.
`--model` cannot be combined with `--rules-only` (usage error). `models --health` probes each provider; `doctor --offline` skips probes. `encrypt-blobs` refuses to run unless `storage.encrypt_at_rest` is on, then encrypts every plaintext blob with the configured key.

### eval

```bash
clause eval --dataset tests/eval --mock
clause eval --dataset tests/eval --use-llm --output data/eval/qwen.json
```

Scores the engine against annotated contracts and prints precision, recall, F1,
JSON validity, citation accuracy, and latency.

## Configuration

Settings load through `SettingsLoader`: `config/app.yaml`, `config/models.yaml`,
`config/local.yaml` (gitignored), then environment variables, then flags.

- `--root <dir>` picks a project; `CLAUSE_ROOT` is the fallback.
- `CLAUSE_CONFIG_DIR` points at a different config directory.
- `CLAUSE_MODELS__...` style environment overrides follow the engine's
  `config` module.

No command needs the web app, the database, or a running API. `list`, `get`,
`ask`, `compare`, and `export` in the MCP server use the local database; the CLI
equivalents work on report JSON files.

See also: [MCP server](MCP.md) and the [Agent Skill](SKILL.md).
