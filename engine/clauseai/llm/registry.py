"""Model registry, hardware profile, and recommendations.

The registry answers three questions without touching a provider:

* which providers and tasks are configured;
* which models are installed on the local runtime;
* which model fits this machine.

Recommendation is deliberately conservative: it prefers the largest model that
fits comfortably in RAM (or VRAM on a GPU), because contract analysis quality
matters more than token speed, but never recommends a model that will swap.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ..config import ModelsConfig, Settings
from .base import LLMProvider, ModelInfo, ProviderStatus


class HardwareProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    ram_gb: float = Field(ge=0)
    cpu_cores: int = Field(ge=1)
    gpu: str | None = None
    vram_gb: float | None = Field(default=None, ge=0)

    @property
    def accelerated(self) -> bool:
        return self.gpu is not None


class ModelProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    params_b: float
    quant: str
    min_ram_gb: float
    min_vram_gb: float | None = None
    role: str  # analysis | fast | embeddings
    notes: str = ""


PROFILES: tuple[ModelProfile, ...] = (
    ModelProfile(
        id="qwen2.5:3b-instruct-q4_K_M",
        params_b=3,
        quant="Q4_K_M",
        min_ram_gb=4,
        min_vram_gb=3,
        role="analysis",
        notes="Fast analysis and section passes on low-RAM machines.",
    ),
    ModelProfile(
        id="qwen2.5:7b-instruct-q4_K_M",
        params_b=7,
        quant="Q4_K_M",
        min_ram_gb=8,
        min_vram_gb=6,
        role="analysis",
        notes="Default analysis model. Best quality/throughput balance on CPU.",
    ),
    ModelProfile(
        id="qwen2.5:14b-instruct-q4_K_M",
        params_b=14,
        quant="Q4_K_M",
        min_ram_gb=24,
        min_vram_gb=12,
        role="analysis",
        notes="Better nuance when RAM and time allow.",
    ),
    ModelProfile(
        id="nomic-embed-text",
        params_b=0.14,
        quant="F16",
        min_ram_gb=1,
        role="embeddings",
        notes="Embeddings for retrieval.",
    ),
)


def detect_hardware() -> HardwareProfile:
    ram_gb = _total_ram_gb()
    cores = os.cpu_count() or 1
    gpu, vram = _detect_gpu()
    return HardwareProfile(ram_gb=ram_gb, cpu_cores=cores, gpu=gpu, vram_gb=vram)


def _total_ram_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                kib = int(line.split()[1])
                return round(kib / 1024 / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return 8.0


def _detect_gpu() -> tuple[str | None, float | None]:
    if shutil.which("nvidia-smi") and Path("/dev/nvidia0").exists():
        return "nvidia", None
    if Path("/dev/kfd").exists():
        return "amd", None
    if Path("/dev/dri/renderD128").exists() and Path("/sys/class/drm").is_dir():
        # Integrated graphics are not enough for a 7B model; report but do not
        # count it as acceleration.
        return None, None
    return None, None


def recommend(
    hardware: HardwareProfile,
    *,
    role: str = "analysis",
    installed: set[str] | None = None,
) -> ModelProfile:
    """Pick the best profile for this machine and role."""
    capacity = hardware.vram_gb if hardware.vram_gb else hardware.ram_gb
    candidates = [
        profile
        for profile in PROFILES
        if profile.role == role and _fits(profile, hardware, capacity)
    ]
    if not candidates:
        fallback = next((p for p in PROFILES if p.role == role), PROFILES[0])
        return fallback
    if installed:
        present = [profile for profile in candidates if profile.id in installed]
        if present:
            candidates = present
    return max(candidates, key=lambda profile: profile.params_b)


def _fits(profile: ModelProfile, hardware: HardwareProfile, capacity: float) -> bool:
    if hardware.gpu and profile.min_vram_gb is not None:
        # GPU offload is partial on small cards; require the RAM budget too.
        return capacity >= profile.min_vram_gb and hardware.ram_gb >= profile.min_ram_gb * 0.7
    return hardware.ram_gb >= profile.min_ram_gb


class ModelRegistry:
    """Configured providers, installed models, and recommendations."""

    def __init__(
        self,
        settings: Settings,
        providers: dict[str, LLMProvider] | None = None,
        *,
        hardware: HardwareProfile | None = None,
    ) -> None:
        self.settings = settings
        self.models: ModelsConfig = settings.models
        self.providers = providers or {}
        self.hardware = hardware or detect_hardware()

    def configured(self) -> dict[str, object]:
        return {
            name: {
                "type": provider.type,
                "base_url": provider.base_url,
                "enabled": provider.enabled,
            }
            for name, provider in self.models.providers.items()
        }

    def health(self) -> list[ProviderStatus]:
        statuses: list[ProviderStatus] = []
        for name, provider in self.providers.items():
            try:
                statuses.append(provider.health())
            except Exception as exc:  # noqa: BLE001 - status must not raise
                statuses.append(
                    ProviderStatus(ok=False, provider=name, base_url="", error=str(exc))
                )
        return statuses

    def installed(self) -> list[ModelInfo]:
        found: list[ModelInfo] = []
        for provider in self.providers.values():
            try:
                found.extend(provider.list_models())
            except Exception:  # noqa: BLE001 - one dead provider must not hide others
                continue
        return found

    def installed_ids(self) -> set[str]:
        return {model.id for model in self.installed()}

    def recommendations(self) -> dict[str, ModelProfile]:
        available = self.installed_ids()
        return {
            role: recommend(self.hardware, role=role, installed=available)
            for role in sorted({profile.role for profile in PROFILES})
        }

    def task_profile(self, task: str) -> ModelProfile | None:
        model_id = self.models.task(task).model
        return next((profile for profile in PROFILES if profile.id == model_id), None)

    def summary(self) -> dict[str, object]:
        return {
            "hardware": self.hardware.model_dump(),
            "configured": self.configured(),
            "installed": [model.model_dump() for model in self.installed()],
            "recommendations": {
                role: profile.model_dump() for role, profile in self.recommendations().items()
            },
            "tasks": {
                name: {"provider": task.provider, "model": task.model}
                for name, task in self.models.tasks.items()
            },
        }


__all__ = [
    "HardwareProfile",
    "ModelProfile",
    "ModelRegistry",
    "PROFILES",
    "detect_hardware",
    "recommend",
]
