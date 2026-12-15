"""The benchmark generator and its report stay honest."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _bench():
    spec = importlib.util.spec_from_file_location(
        "bench_script", ROOT / "scripts" / "isolated" / "bench.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_generated_document_is_forty_pages_of_contract_text() -> None:
    bench = _bench()
    data = bench.build_long_document()

    text = data.decode()
    assert text.count("Page ") == 40
    assert len(text.split()) == 40 * 500 + 80


def test_rendered_report_has_latency_and_memory_tables() -> None:
    bench = _bench()
    timings = bench.Timings()
    timings.add(0.1)
    timings.add(0.2)
    results = {
        "sample": {
            "stages": {"parse": timings},
            "memory": {
                "start_rss_kb": 1024.0,
                "end_rss_kb": 2048.0,
                "growth_kb": 1024.0,
                "clauses": 8.0,
                "words": 136.0,
            },
        }
    }

    text = bench.render(results, runs=2)

    assert "| Case | Stage | Runs | p50 | p95 | max | mean |" in text
    assert "| sample | parse | 2 | 0.150 |" in text
    assert "| sample | 8 | 136 |" in text
    assert "| no |" in text
