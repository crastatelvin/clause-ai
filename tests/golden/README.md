# Golden report snapshots

One JSON report per sample document and mode:

| file | what it pins |
| --- | --- |
| `sample_nda.rules.json` | rules-only analysis of `sample_docs/sample_nda.txt` |
| `sample_nda.mock.json` | the same document through the rules plus the mock model |
| `sample_employment.rules.json` | rules-only analysis of `sample_docs/sample_employment.txt` |
| `sample_employment.mock.json` | the same document through the rules plus the mock model |

Each snapshot is the whole `Report`: findings with their evidence offsets, the
severity counts, the score, the missing protections, the clauses, the coverage,
and the provenance. That makes any change to the engine visible as a diff in one
readable file.

Volatile values are normalised before comparison so a run is reproducible:
`analysis_id`, document `id`, `created_at`, `generated_at`, and `duration_ms`.

## Updating

```bash
CLAUSE_UPDATE_GOLDEN=1 .venv/bin/pytest tests/test_golden_reports.py -q
git diff tests/golden
```

Read the diff before committing it. A snapshot that changes without a rule or
scoring change is a bug, not a snapshot update.
