"""Latency and memory benchmark for the local analysis pipeline.

Runs parse, rules, structured LLM (mock by default), and grounded chat on the
bundled sample and on a generated 40-page contract. Writes docs/PERFORMANCE.md
with p50/p95/max wall time, RSS, and a leak check across runs.

`--llm` additionally measures the configured real model on the sample with two
runs; it needs a running Ollama and is never part of the gate.
"""

from __future__ import annotations

import argparse
import gc
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

from clauseai.cli import _mock_router  # noqa: E402
from clauseai.config import load_settings  # noqa: E402
from clauseai.llm.router import LLMRouter  # noqa: E402
from clauseai.models import AnalysisOptions  # noqa: E402
from clauseai.services.analyze import analyze_bytes, extract_document  # noqa: E402
from clauseai.services.chat import complete_chat  # noqa: E402

SAMPLE = ROOT / "sample_docs" / "sample_nda.txt"
DOC = ROOT / "docs" / "PERFORMANCE.md"
PAGES = 40


def _rss_kb() -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return 0


def build_long_document(pages: int = PAGES) -> bytes:
    """A 40-page contract: each page is 500 words drawn from the sample NDA."""
    words = SAMPLE.read_text(encoding="utf-8").split()
    blocks: list[str] = []
    cursor = 0
    for page in range(1, pages + 1):
        chunk = [words[(cursor + index) % len(words)] for index in range(500)]
        cursor += len(chunk)
        blocks.append(f"Page {page}\n\n" + " ".join(chunk))
    return ("\n\n".join(blocks) + "\n").encode()


@dataclass
class Timings:
    values: list[float] = field(default_factory=list)

    def add(self, seconds: float) -> None:
        self.values.append(seconds)

    def summary(self) -> dict[str, float]:
        ordered = sorted(self.values)
        return {
            "runs": float(len(ordered)),
            "p50": statistics.median(ordered),
            "p95": ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))],
            "max": ordered[-1],
            "mean": statistics.fmean(ordered),
        }


def _measure(fn: Callable[[], Any], timings: Timings, runs: int) -> Any:
    result: Any = None
    for _ in range(runs):
        gc.collect()
        start = time.perf_counter()
        result = fn()
        timings.add(time.perf_counter() - start)
    return result


def bench_case(
    name: str,
    data: bytes,
    router: LLMRouter,
    runs: int,
    *,
    measure_llm: bool,
) -> tuple[dict[str, Timings], dict[str, float]]:
    stages: dict[str, Timings] = {key: Timings() for key in ("parse", "rules", "llm", "chat")}
    parsed = extract_document(data, f"{name}.txt")
    rules_report = analyze_bytes(
        data, f"{name}.txt", AnalysisOptions(use_llm=False), router=router
    )

    _measure(lambda: extract_document(data, f"{name}.txt"), stages["parse"], runs)
    _measure(
        lambda: analyze_bytes(
            data, f"{name}.txt", AnalysisOptions(use_llm=False), router=router
        ),
        stages["rules"],
        runs,
    )

    llm_report = rules_report
    if measure_llm:
        llm_report = _measure(
            lambda: analyze_bytes(
                data, f"{name}.txt", AnalysisOptions(use_llm=True), router=router
            ),
            stages["llm"],
            runs,
        )

    _measure(
        lambda: complete_chat(
            llm_report,
            [],
            "What is the governing law and liability cap?",
            router=router,
        ),
        stages["chat"],
        runs,
    )

    gc.collect()
    start_rss = _rss_kb()
    for _ in range(runs):
        complete_chat(
            llm_report, [], "What is the governing law and liability cap?", router=router
        )
    gc.collect()
    end_rss = _rss_kb()

    return stages, {
        "start_rss_kb": float(start_rss),
        "end_rss_kb": float(end_rss),
        "growth_kb": float(end_rss - start_rss),
        "clauses": float(len(parsed.clauses)),
        "words": float(len(parsed.text.split())),
    }


def _row(stage: str, timing: Timings) -> str:
    summary = timing.summary()
    return (
        f"| {stage} | {int(summary['runs'])} | {summary['p50']:.3f} | "
        f"{summary['p95']:.3f} | {summary['max']:.3f} | {summary['mean']:.3f} |"
    )


def render(results: dict[str, Any], runs: int) -> str:
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# Performance",
        "",
        f"Measured {stamp} with `scripts/isolated/bench.sh --runs {runs}`.",
        "Mock LLM runs in-process, so they measure pipeline and prompt overhead,",
        "not model inference; real-model numbers need `--llm` and a running Ollama.",
        "",
        "## Environment",
        "",
        f"- Host: {platform.platform()}",
        f"- Python: {platform.python_version()}",
        f"- CPU cores: {os.cpu_count()}",
        "",
        "## Latency (seconds)",
        "",
        "| Case | Stage | Runs | p50 | p95 | max | mean |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for case, payload in results.items():
        for stage, timing in payload["stages"].items():
            if timing.values:
                lines.append(_row(stage, timing).replace("| ", f"| {case} | ", 1))

    lines += [
        "",
        "## Memory",
        "",
        "| Case | Clauses | Words | Start RSS | End RSS | Growth | Leak |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for case, payload in results.items():
        memory = payload["memory"]
        leak = "no" if memory["growth_kb"] < 32 * 1024 else "YES"
        lines.append(
            f"| {case} | {int(memory['clauses'])} | {int(memory['words'])} | "
            f"{memory['start_rss_kb'] / 1024:.1f} MB | "
            f"{memory['end_rss_kb'] / 1024:.1f} MB | "
            f"{memory['growth_kb'] / 1024:.1f} MB | {leak} |"
        )

    lines += [
        "",
        "## Notes",
        "",
        "- The 40-page document repeats the sample NDA with page markers; it is",
        "  deliberately larger than the sample but still plain text.",
        "- A leak is flagged when RSS grows by more than 32 MB across the chat",
        "  loop after warm-up. Python allocator noise rarely exceeds a few MB.",
        "- `sample-real` uses the configured Ollama model (7B on this host) and",
        "  only two runs per stage, so its p95 is the slower of two samples.",
        "- These numbers are for one CPU-only laptop; they are a regression",
        "  baseline, not a hardware benchmark.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=10, help="runs per stage (default 10)")
    parser.add_argument("--llm", action="store_true", help="also measure the real model")
    parser.add_argument("--output", type=Path, default=DOC)
    args = parser.parse_args()
    runs = max(1, args.runs)

    long_doc = build_long_document()
    mock = _mock_router()
    results: dict[str, Any] = {}
    for name, data in (("sample", SAMPLE.read_bytes()), ("40-page", long_doc)):
        stages, memory = bench_case(name, data, mock, runs, measure_llm=True)
        results[name] = {"stages": stages, "memory": memory}
        print(f"[done] {name} ({len(data)} bytes)")

    if args.llm:
        settings = load_settings(ROOT)
        real = LLMRouter(settings.models)
        stages, memory = bench_case("sample-real", SAMPLE.read_bytes(), real, 2, measure_llm=True)
        results["sample-real"] = {"stages": stages, "memory": memory}
        print(f"[done] sample-real ({settings.models.tasks['analysis'].model})")

    args.output.write_text(render(results, runs))
    print(f"report: {args.output.relative_to(ROOT)}")
    leaked = [
        name
        for name, payload in results.items()
        if payload["memory"]["growth_kb"] >= 32 * 1024
    ]
    if leaked:
        print(f"[fail] possible leak: {', '.join(leaked)}", file=sys.stderr)
        return 1
    print("[ok] benchmark complete; no leak detected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
