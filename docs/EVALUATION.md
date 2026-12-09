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
| runtime | Ollama on `127.0.0.1:11435`, CPU inference, no GPU, 23 GB RAM |
| models | `qwen2.5:3b-instruct-q4_K_M` (1.9 GB), `qwen2.5:7b-instruct-q4_K_M` (4.7 GB) |

A 14B model was not available on this machine, so the comparison is 3B versus
7B. Both were run on the full dataset, twelve contracts each.

**Read the rules numbers as a regression result, not an estimate.** The rule
repair in M3-15 was written against the wording this dataset exposed, so the
pack is measured in-sample. See "Integrity" below.

## Headline (after the M3-15 rule repair)

| mode | precision | recall | F1 | JSON validity | citation accuracy | median latency |
| --- | --- | --- | --- | --- | --- | --- |
| rules only | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 4 ms |
| 3B + rules | 1.00 | 1.00 | 1.00 | 0.92 | 1.00 | 80.1 s |
| 7B + rules | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 171.9 s |

Detection totals are identical in all three runs: 37 true positives, 0 false
positives, 0 false negatives over 12 contracts.

| metric | rules | 3B | 7B |
| --- | --- | --- | --- |
| protection precision | 0.52 | 0.52 | 0.52 |
| protection recall | 0.92 | 0.92 | 0.92 |
| score-band pass rate | 10/12 | 10/12 | 10/12 |
| p95 latency | 4 ms | 126.0 s | 207.2 s |
| errors | 0 | 0 | 0 |

Those latencies were measured while the full test suite was running in
parallel, so they are inflated. Measured on an otherwise idle machine, one
contract at a time: 3B 62.0 s, 7B 117.5 s median. Earlier 12-contract runs on an
idle machine gave 50.9 s and 101.9 s.

## Before the rule repair (M3-12)

| mode | precision | recall | F1 | true positives | false positives | false negatives |
| --- | --- | --- | --- | --- | --- | --- |
| rules only | 0.95 | 0.56 | 0.70 | 20 | 1 | 16 |

The dataset named every miss, and each one was a pattern narrower than the
clause it should catch. `tests/eval/README.md` lists the nine fixes and the
wording that now fires.

## What this says

1. **Detection is the rule pack's job.** Both models produced exactly the same
   findings as the rules alone, before and after the repair. The LLM stage adds
   the narrative (summary, concerns, verdict); it does not add or remove rule
   findings, because findings are always assembled from `rules_result` and the
   model output is validated into `AIAnalysis` separately. Model choice cannot
   improve or damage F1.
2. **JSON validity is not free.** The 7B model returned schema-valid output on
   all twelve contracts; the 3B model missed one, where the analysis stage hit
   the 300 s task timeout while the test suite was running. The engine degraded
   the way it is designed to: the report was still built from the rules and the
   case was counted as invalid rather than failing the run. Latency headroom is
   a correctness concern on slow hardware, not just a comfort one.
3. **Citations are accurate, not just present.** All 37 findings across the
   twelve contracts point at offsets that slice real document text which
   contains the quoted excerpt.
4. **Two contracts still score above the reviewer's band.** `license_anti_assignment`
   and `reseller_termination` both land at 100/CRITICAL; the annotations expect
   40-80 and 50-90. The findings are right, so this is score calibration, not
   detection: with a high finding plus a missing critical protection, formula v2
   saturates. Recorded here rather than fixed by widening the annotations.
5. **Protection precision (0.52) is a document-type problem.** The pack reports
   a missing force majeure or IP clause in NDAs and DPAs where a reviewer does
   not expect one. The dataset forbids those reports, so they count against
   precision. The fix is document-type-aware protection expectations, which is a
   hardening item, not a rule tweak.

## Integrity

The M3-12 run was a real measurement of an untouched pack. The M3-15 repair was
then written against the wording that run exposed, which makes the current 1.00
in-sample. It proves the fixes work and that nothing regressed; it does not
estimate performance on unseen contracts.

To get an honest estimate again: add contracts that were not used to repair a
rule, hand-write their annotations, and leave them out of the repair loop. The
loader validates any new pair, so adding a contract is one `.txt`, one `.json`,
and one line in the README table.

## Narrative quality (sample)

Three contracts were analysed with both models before the rule repair and the
`AIAnalysis` payload was inspected directly.

| contract | model | status | summary chars | concerns | names a fired rule |
| --- | --- | --- | --- | --- | --- |
| `saas_one_sided` | 3B | ok | 228 | 7 | yes |
| `saas_one_sided` | 7B | ok | 343 | 5 | yes |
| `nda_perpetual` | 3B | ok | 200 | 4 | yes |
| `nda_perpetual` | 7B | ok | 362 | 4 | yes |
| `vendor_balanced` | 3B | ok | 245 | 5 | n/a (no findings) |
| `vendor_balanced` | 7B | ok | 261 | 2 | n/a (no findings) |

The 7B model writes longer summaries and, on the contract with the most
findings, fewer and therefore better-prioritised concerns. The difference is
real but modest, and it costs 2x the latency.

## Decision: which model is the default

| task | model | why |
| --- | --- | --- |
| `analysis` | `qwen2.5:7b-instruct-q4_K_M` | produces the report the user reads; longer, better-prioritised narrative at 1.0-1.7 min per contract on CPU, inside the 300 s task timeout when the machine is not otherwise loaded |
| `section` | `qwen2.5:3b-instruct-q4_K_M` | runs once per section in map-reduce; 2x faster with no measured loss, and section briefs are short |
| `chat` | `qwen2.5:7b-instruct-q4_K_M` | answers are short but must stay grounded in retrieved passages; the larger model follows the citation instruction more closely |
| `embeddings` | `nomic-embed-text` | 768 dimensions, fast on CPU |

This matches `config/models.yaml`. The measurement that justifies it is latency
and narrative quality, not detection accuracy: detection is identical.

**On slower hardware, override to 3B.** The 3B run lost one contract to the
300 s analysis timeout while the machine was busy. `clause eval --model` and the
API both accept an override, and the 3B model is a documented drop-in with no
measured accuracy loss.

## Reproducing

Evaluation output goes wherever `--output` points; `data/` is ignored by git, so
the artifacts of a run are not committed. To compare two runs:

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
