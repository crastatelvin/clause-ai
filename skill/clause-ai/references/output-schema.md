# Report contract

`clause analyze --output report.json` writes this object. The API returns the
same shape, and the MCP tools return it inside `data.report`.

```json
{
  "analysis_id": "an_...",
  "document": {
    "id": "doc_...",
    "filename": "contract.pdf",
    "mime": "application/pdf",
    "sha256": "hex",
    "size_bytes": 12345,
    "page_count": 3,
    "word_count": 1450,
    "char_count": 9120,
    "created_at": "2026-01-01T00:00:00Z"
  },
  "options": {
    "depth": "balanced",
    "jurisdiction": "us-generic",
    "language": "en",
    "use_llm": true,
    "model": null,
    "include_clauses": true
  },
  "risk_score": {
    "overall": 72,
    "level": "HIGH",
    "counts": {"critical": 1, "high": 2, "medium": 1, "low": 3},
    "formula_version": "v2",
    "explanation": "..."
  },
  "dimensions": [{"dimension": "liability", "score": 80, "finding_count": 2}],
  "risks": [
    {
      "id": "r1",
      "rule_id": "unlimited_liability",
      "name": "Unlimited liability",
      "dimension": "liability",
      "severity": "critical",
      "confidence": 0.92,
      "evidence": {
        "char_start": 1200,
        "char_end": 1340,
        "excerpt": "...",
        "sentence": "...",
        "section": "Liability"
      },
      "section": "Liability",
      "explanation": "...",
      "recommendation": "...",
      "legal_basis": null,
      "source": "rule",
      "tags": []
    }
  ],
  "missing_clauses": [
    {"id": "limitation_of_liability", "name": "...", "severity": "high",
     "explanation": "...", "recommendation": "..."}
  ],
  "clauses": [
    {"id": "c1", "index": 0, "type": "clause", "text": "...",
     "char_start": 0, "char_end": 300, "section": "Confidentiality",
     "page": 1, "word_count": 48}
  ],
  "sections": [
    {"id": "s1", "title": "Confidentiality", "level": 1,
     "char_start": 0, "char_end": 800, "page": 1}
  ],
  "ai_analysis": {
    "enabled": true,
    "status": "ok",
    "summary": "...",
    "concerns": [],
    "reason": null
  },
  "coverage": {
    "sections_total": 7,
    "sections_analyzed": 7,
    "chars_total": 9120,
    "chars_analyzed": 9120,
    "truncated": false,
    "strategy": "whole_document"
  },
  "provenance": {
    "app_version": "2.0.0",
    "rules_version": "core-us-generic_v1+4081f2928698",
    "prompt_version": "...",
    "provider": "ollama",
    "model": "qwen2.5:7b-instruct-q4_K_M",
    "generated_at": "2026-01-01T00:00:00Z",
    "duration_ms": 4200
  }
}
```

## Guarantees

- `analysis_id` is unique and stable; a stored report keeps the score it was
  generated with.
- Every risk's `evidence.char_start`/`char_end` slice the uploaded text and are
  non-empty. Citation checks depend on this.
- `clauses[].id` is the citation unit (`c4`). Chunk ids (`ck_0004`) never appear
  in a report.
- `coverage.truncated` is true when only part of the document was analysed; say
  so rather than implying full coverage.
- `ai_analysis.status` is `ok`, `disabled`, or `error`. A rules-only report is
  still a complete report.

## CLI envelope

```json
{"ok": true, "data": {"report": {...}, "output": "report.json"},
 "meta": {"command": "analyze", "version": "2.0.0"}}
```

MCP tools place the same report under `data.report`, and errors under
`error.code` / `error.message` / `error.detail`.
