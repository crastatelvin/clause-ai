# Performance

Measured 2026-12-15 09:21 UTC with `scripts/isolated/bench.sh --runs 10`.
Mock LLM runs in-process, so they measure pipeline and prompt overhead,
not model inference; real-model numbers need `--llm` and a running Ollama.

## Environment

- Host: Linux-7.3.8-1-cachyos-x86_64-with-glibc2.44
- Python: 3.12.16
- CPU cores: 6

## Latency (seconds)

| Case | Stage | Runs | p50 | p95 | max | mean |
| --- | --- | --- | --- | --- | --- | --- |
| sample | parse | 10 | 0.002 | 0.003 | 0.003 | 0.002 |
| sample | rules | 10 | 0.007 | 0.010 | 0.010 | 0.007 |
| sample | llm | 10 | 0.007 | 0.025 | 0.025 | 0.009 |
| sample | chat | 10 | 0.001 | 0.001 | 0.001 | 0.001 |
| 40-page | parse | 10 | 0.064 | 0.097 | 0.097 | 0.063 |
| 40-page | rules | 10 | 0.442 | 0.586 | 0.586 | 0.430 |
| 40-page | llm | 10 | 0.571 | 0.583 | 0.583 | 0.533 |
| 40-page | chat | 10 | 0.001 | 0.002 | 0.002 | 0.001 |
| sample-real | parse | 2 | 0.002 | 0.002 | 0.002 | 0.002 |
| sample-real | rules | 2 | 0.006 | 0.006 | 0.006 | 0.006 |
| sample-real | llm | 2 | 148.095 | 184.802 | 184.802 | 148.095 |
| sample-real | chat | 2 | 28.814 | 44.632 | 44.632 | 28.814 |

## Memory

| Case | Clauses | Words | Start RSS | End RSS | Growth | Leak |
| --- | --- | --- | --- | --- | --- | --- |
| sample | 8 | 136 | 63.4 MB | 63.4 MB | 0.0 MB | no |
| 40-page | 40 | 20080 | 65.4 MB | 65.4 MB | 0.0 MB | no |
| sample-real | 8 | 136 | 69.1 MB | 69.1 MB | 0.0 MB | no |

## Notes

- The 40-page document repeats the sample NDA with page markers; it is
  deliberately larger than the sample but still plain text.
- A leak is flagged when RSS grows by more than 32 MB across the chat
  loop after warm-up. Python allocator noise rarely exceeds a few MB.
- `sample-real` uses the configured Ollama model (7B on this host) with two
  runs per stage, so its p95 is the slower of two samples.
- These numbers are for one CPU-only laptop; they are a regression
  baseline, not a hardware benchmark.
