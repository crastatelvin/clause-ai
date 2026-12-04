"""Model registry and hardware-based recommendations."""

from __future__ import annotations

from clauseai.config import load_settings
from clauseai.llm.base import ModelInfo, ProviderStatus
from clauseai.llm.registry import (
    PROFILES,
    HardwareProfile,
    ModelRegistry,
    detect_hardware,
    recommend,
)


def _hw(ram: float, *, gpu: str | None = None, vram: float | None = None) -> HardwareProfile:
    return HardwareProfile(ram_gb=ram, cpu_cores=4, gpu=gpu, vram_gb=vram)


def test_detected_hardware_is_plausible() -> None:
    hardware = detect_hardware()

    assert hardware.ram_gb > 0
    assert hardware.cpu_cores >= 1


def test_recommendation_scales_with_ram() -> None:
    assert recommend(_hw(6), role="analysis").id == "qwen2.5:3b-instruct-q4_K_M"
    assert recommend(_hw(16), role="analysis").id == "qwen2.5:7b-instruct-q4_K_M"
    assert recommend(_hw(32), role="analysis").id == "qwen2.5:14b-instruct-q4_K_M"


def test_recommendation_prefers_installed_model() -> None:
    installed = {"qwen2.5:3b-instruct-q4_K_M"}

    choice = recommend(_hw(32), role="analysis", installed=installed)

    assert choice.id == "qwen2.5:3b-instruct-q4_K_M"


def test_embeddings_role_is_separate() -> None:
    assert recommend(_hw(16), role="embeddings").id == "nomic-embed-text"


def test_profiles_are_unique() -> None:
    ids = [profile.id for profile in PROFILES]

    assert len(ids) == len(set(ids))


def test_registry_summary_with_fake_provider() -> None:
    class FakeProvider:
        name = "ollama"

        def health(self) -> ProviderStatus:
            return ProviderStatus(ok=True, provider="ollama", base_url="http://127.0.0.1:11435")

        def list_models(self) -> list[ModelInfo]:
            return [
                ModelInfo(
                    id="qwen2.5:7b-instruct-q4_K_M",
                    provider="ollama",
                    size_bytes=4_700_000_000,
                    digest="sha256:abc",
                )
            ]

    registry = ModelRegistry(
        load_settings(),
        {"ollama": FakeProvider()},
        hardware=_hw(16),  # type: ignore[arg-type]
    )

    summary = registry.summary()

    assert summary["hardware"]["ram_gb"] == 16  # type: ignore[index]
    assert summary["installed"][0]["id"] == "qwen2.5:7b-instruct-q4_K_M"  # type: ignore[index]
    assert summary["recommendations"]["analysis"]["id"] == "qwen2.5:7b-instruct-q4_K_M"  # type: ignore[index]
    assert registry.installed_ids() == {"qwen2.5:7b-instruct-q4_K_M"}


def test_task_profile_matches_configured_model() -> None:
    registry = ModelRegistry(load_settings(), {}, hardware=_hw(16))

    profile = registry.task_profile("analysis")

    assert profile is not None
    assert profile.id == "qwen2.5:7b-instruct-q4_K_M"
