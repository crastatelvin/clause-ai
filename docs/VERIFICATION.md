# Milestone 3 verification

Evidence that the risk engine v2, retrieval, and grounded chat work together on
this machine. Every number comes from a command recorded below; nothing here is
estimated.

## Gates

| gate | command | result |
| --- | --- | --- |
| lint | `.venv/bin/ruff check .` | all checks passed |
| types | `.venv/bin/mypy engine/clauseai` | no issues, 91 source files |
| tests | `.venv/bin/pytest tests -q` | 947 passed |
| verify | `./scripts/verify.sh --fast` | pass (web build skipped, `web/` not implemented) |
| risk F1 | `clause eval --dataset tests/eval` | 1.00 (baseline 0.70, see below) |

## Risk accuracy against the annotated dataset

| stage | precision | recall | F1 |
| --- | --- | --- | --- |
| baseline (M3-12, untouched pack) | 0.95 | 0.56 | 0.70 |
| after the M3-15 rule repair | 1.00 | 1.00 | 1.00 |

The post-repair number is in-sample: the fixes were written against the wording
that baseline run exposed. `docs/EVALUATION.md` states that plainly and explains
how to restore an honest estimate (add contracts, do not repair rules against
them).

## End-to-end run on the sample NDA

Local stack, real Ollama (`127.0.0.1:11435`), CPU inference, temporary database:

```bash
source scripts/isolated/env.sh
.venv/bin/python scripts/isolated/e2e_verify.py --json-out data/verification/e2e-m3.json
```

The run below used `qwen2.5:7b-instruct-q4_K_M` for analysis and chat, and
`nomic-embed-text` for chunk vectors. The harness uploads the sample NDA through
the API, lets the worker consume both jobs, then asks each finished report
*"How long must the recipient keep confidential information?"*.

| step | observation |
| --- | --- |
| rules-only analysis | 0.6 s, score 100/CRITICAL, findings `data_sharing`, `unlimited_liability`, `governing_law_unfavorable` |
| coverage (rules) | 7 of 7 sections, 1006 of 1006 characters, `truncated: false`, `strategy: rules_only` |
| provenance | `rules_version: core_v1+a3431409da69`, provider `rules`, `ai_status: disabled` |
| grounding index (rules) | 8 chunks, exact offsets |
| grounded chat (rules) | 7.3 s, answer cited `[c4]`, 1 source, offsets resolve to real document text |
| LLM analysis (7B) | 93.0 s, `ai_status: ok`, 133-character summary, provider `ollama` |
| coverage (LLM) | 7 of 7 sections, 992 of 1006 characters, `truncated: false`, `strategy: single_pass` |
| grounding index (LLM) | 8 chunks, exact offsets |
| grounded chat (LLM) | 7.4 s, answer cited `[c4]`, 1 source, offsets resolve |

Chat latency follows model warmth: the same question took 23 s and 53 s on cold
runs of the same build, so only the answer and its citations are assertions; the
seconds are observations.

Citations resolve: every source's `char_start`/`char_end` slice non-empty text
from the uploaded document, which is also enforced as a test
(`tests/test_indexing.py`, `tests/api/test_chat.py`). Across runs the model wrote
both `[c4]` and `[ck_0004]`; both are reported to the client as the report-level
clause id `c4`.

No truncation beyond coverage: both runs analysed every section, and the LLM run
dropped only 14 characters of whitespace normalisation, with
`coverage.truncated` false and `sections_analyzed == sections_total`.

## Retrieval and chat contract, as verified

* An analysis is indexed when its job finishes: chunks with exact document
  offsets, embeddings when the local embedder is available, an FTS index always.
  Indexing never fails an analysis - a broken embedder degrades to lexical
  search and the job result records the mode.
* Chat retrieves per question inside one analysis, fuses keyword and vector
  results with RRF, and answers from those passages only.
* A question with no matching passage is answered with
  "I could not find that in this document." without calling the model.
* An answer that cites none of the retrieved passages is rewritten to that same
  message, and the thread stores the rewritten text, not the ungrounded tokens
  the client already saw streaming.
* Citations are reported as report-level clause ids whether the model copied the
  clause id (`c4`) or the passage id it was shown (`ck_0004`).
* `sources` in the done event carry chunk id, clause id, section, page, offsets,
  and a bounded quote, which is what a UI needs to jump to the text.

## Known gaps at the end of M3

* Score calibration: two annotated contracts land at 100/CRITICAL where the
  reviewer expected a lower band. The findings are right; formula v2 saturates
  when a high finding meets a missing critical protection.
* Protection precision 0.52: the pack reports protections missing in document
  types that do not need them (NDAs, DPAs). Fixing this needs document-type
  awareness, not pattern work.
* Latency: the 7B analysis took 93.0-136.8 s across four runs on an otherwise
  idle CPU, and chat 7-53 s depending on model warmth. Provider failures degrade
  to a rules-only report instead of failing the analysis.
