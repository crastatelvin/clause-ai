# Evaluation

How the engine actually performs, measured against
[`tests/eval`](../tests/eval/README.md) on this machine. Every number here comes
from a committed command, and the raw JSON is reproducible by running the same
command again.

```bash
clause eval --dataset tests/eval --output data/eval/eval-rules.json
clause eval --dataset tests/eval --use-llm --model qwen2.5:3b-instruct-q4_K_M --output data/eval/eval-qwen3b.json
clause eval --dataset tests/eval --use-llm --model qwen2.5:7b-instruct-q4_K_M --output data/eval/eval-qwen7b.json
```

## Environment

| item | value |
| --- | --- |
| dataset | 12 annotated contracts, 3 of them clean (negative controls) |
| rule pack | `core_v1` + digest, generic jurisdiction |
| scoring | formula v2 |
| runtime | Ollama on `127.0.0.1:11435`, CPU inference, no GPU |
| models | `qwen2.5:3b-instruct-q4_K_M` (1.9 GB), `qwen2.5:7b-instruct-q4_K_M` (4.7 GB) |

A 14B model was not available on this machine, so the comparison is 3B versus
7B. Both were run on the full dataset, twelve contracts each.

## Headline

| mode | precision | recall | F1 | JSON validity | citation accuracy | median latency |
| --- | --- | --- | --- | --- | --- | --- |
| rules only | 0.95 | 0.56 | 0.70 | 1.00 | 1.00 | 1 ms |
| 3B + rules | 0.95 | 0.56 | 0.70 | 1.00 | 1.00 | 50.9 s |
| 7B + rules | 0.95 | 0.56 | 0.70 | 1.00 | 1.00 | 101.9 s |

Totals are identical in all three runs: 20 true positives, 1 false positive,
16 false negatives over 12 contracts.

| metric | rules | 3B | 7B |
| --- | --- | --- | --- |
| protection precision | 0.52 | 0.52 | 0.52 |
| protection recall | 0.92 | 0.92 | 0.92 |
| score-band pass rate | 11/12 | 11/12 | 11/12 |
| mean latency | 1 ms | 52.6 s | 98.7 s |
| p95 latency | 1 ms | 72.0 s | 128.8 s |
| errors | 0 | 0 | 0 |

## What this says

1. **Detection is the rule pack's job.** Both models produced exactly the same
   findings as the rules alone. The LLM stage adds the narrative (summary,
   concerns, verdict); it does not add or remove rule findings in this pipeline,
   because findings are always assembled from `rules_result` and the model
   output is validated into `AIAnalysis` separately. Model choice therefore
   cannot currently improve or damage F1.
2. **JSON validity is 1.00 in both models.** Every case returned schema-valid
   structured output within the retry and map-reduce fallbacks of the stage.
   The 3B model is not flakier than the 7B model on this dataset.
3. **Citations are accurate, not just present.** All 21 findings across the
   twelve contracts point at offsets that slice real document text which
   contains the quoted excerpt.
4. **Recall is the real gap: 0.56.** Every miss is a rule whose pattern is
   narrower than the clause it should catch - "within ninety (90) days",
   "renews automatically", "assigns to Client all right, title, and interest",
   "three (3) years", "liability ... is unlimited", "the undersigned individual
   personally guarantees", "may amend these terms". The list is recorded in
   `tests/eval/README.md` and is what the M3-15 rule tests repair.
5. **One false positive**: `governing_law_unfavorable` fires on English law
   even though the pack lists England as acceptable.
6. **Protection precision (0.52) is low by design of the annotations, not the
   engine**: the pack reports a missing force majeure or IP clause in contracts
   where a reviewer would not expect one (NDAs, DPAs). The dataset forbids those
   reports, so they count against precision. The fix is document-type-aware
   protection expectations, which is a later hardening item.

## Narrative quality (sample)

Three contracts were analysed with both models and the `AIAnalysis` payload was
inspected directly.

| contract | model | status | summary chars | concerns | names a fired rule |
| --- | --- | --- | --- | --- | --- |
| `saas_one_sided` | 3B | ok | 228 | 7 | yes |
| `saas_one_sided` | 7B | ok | 343 | 5 | yes |
| `nda_perpetual` | 3B | ok | 200 | 4 | yes |
| `nda_perpetual` | 7B | ok | 362 | 4 | yes |
| `vendor_balanced` | 3B | ok | 245 | 5 | n/a (no findings) |
| `vendor_balanced` | 7B | ok | 261 | 2 | n/a (no findings) |

The 7B model writes longer summaries and, on the contract with eight findings,
fewer and therefore better-prioritised concerns. The difference is real but
modest, and it costs 2x the latency.

## Decision: which model is the default

| task | model | why |
| --- | --- | --- |
| `analysis` | `qwen2.5:7b-instruct-q4_K_M` | produces the report the user reads; longer, better-prioritised narrative for 1.7 min per contract on CPU, well inside the 300 s task timeout |
| `section` | `qwen2.5:3b-instruct-q4_K_M` | runs once per section in map-reduce; 2x faster with no measured loss, and section briefs are short |
| `chat` | `qwen2.5:7b-instruct-q4_K_M` | answers are short but must stay grounded in retrieved passages; the larger model follows the citation instruction more closely |
| `embeddings` | `nomic-embed-text` | 768 dimensions, fast on CPU |

This matches `config/models.yaml`. The measurement that justifies it is
latency and narrative quality, not detection accuracy: detection is identical.

On a machine where 1.7 minutes per contract is too slow, `clause eval` and the
API both accept a model override, and the 3B model is a documented drop-in with
no measured accuracy loss.

## Reproducing

The raw reports are written wherever `--output` points. `/tmp` in the commands
above is deliberate: evaluation output is not source, and `data/` is ignored by
git. To compare two runs:

```bash
jq '.metrics' data/eval/eval-qwen3b.json data/eval/eval-qwen7b.json
```

## Known limits

* Twelve contracts is enough to catch pattern bugs, not enough to claim a
  statistical result. Every number here has a wide confidence interval.
* The annotations are one reviewer's judgement. Where the pack and the
  annotation disagreed, the disagreement is listed rather than smoothed over.
* Latency is CPU-only on one machine; it says nothing about GPU or Apple
  silicon performance.
