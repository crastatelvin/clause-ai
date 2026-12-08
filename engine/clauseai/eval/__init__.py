"""Evaluation data: annotated contracts and the loader that validates them."""

from __future__ import annotations

from .dataset import (
    DATASET_ROOT,
    Annotation,
    DatasetError,
    EvalCase,
    ExpectedRisk,
    load_case,
    load_dataset,
)

__all__ = [
    "DATASET_ROOT",
    "Annotation",
    "DatasetError",
    "EvalCase",
    "ExpectedRisk",
    "load_case",
    "load_dataset",
]
