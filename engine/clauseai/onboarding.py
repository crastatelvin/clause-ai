"""Onboarding state, detection, and smoke test.

The wizard's single source of truth is ``data/onboarding.json``. CLI and web
flows both go through this module so they stay idempotent and resumable. Writes
are atomic (temp file + rename) and the file is private (0600).
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import Settings
from .models import AnalysisOptions
from .services import analyze_bytes

SCHEMA_VERSION = 1
ONBOARDING_FILE = "onboarding.json"
SAMPLE_DOCUMENT = "sample_docs/sample_nda.txt"

Status = Literal["not_started", "in_progress", "completed", "skipped"]

STEP_ORDER: tuple[tuple[str, str], ...] = (
    ("environment", "Environment"),
    ("isolation", "Isolation"),
    ("toolchain", "Toolchain"),
    ("runtime", "Runtime"),
    ("models", "Models"),
    ("defaults", "Defaults"),
    ("access", "Access"),
    ("smoke", "Smoke test"),
)
STEP_IDS = tuple(step for step, _ in STEP_ORDER)
STEP_LABELS = dict(STEP_ORDER)
REQUIRED_STEPS = tuple(step for step in STEP_IDS if step != "smoke")


class OnboardingError(Exception):
    """Base class for onboarding failures."""


class InvalidStepError(OnboardingError):
    """The requested step does not exist."""

    def __init__(self, step: str) -> None:
        self.step = step
        super().__init__(f"unknown onboarding step '{step}'")


class InvalidStepValues(OnboardingError):
    """Values submitted for a step failed validation."""

    def __init__(self, step: str, problems: list[str]) -> None:
        self.step = step
        self.problems = problems
        super().__init__(f"invalid values for step '{step}': {'; '.join(problems)}")


class IncompleteOnboarding(OnboardingError):
    """Completion was requested before every required step ran."""

    def __init__(self, missing: list[str]) -> None:
        self.missing = missing
        super().__init__(f"onboarding is missing steps: {', '.join(missing)}")


class EnvironmentInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    os: str = ""
    arch: str = ""
    hostname: str | None = None
    ram_gb: int | None = None
    cpu_cores: int | None = None
    gpu: str | None = None
    disk_free_gb: int | None = None
    python: str | None = None


class IsolationInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: str = ""
    data_dir: str = ""
    models_dir: str = ""
    inside_repo: bool = True


class ToolchainInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    python: str | None = None
    venv: str | None = None
    node: str | None = None
    package_manager: str | None = None
    uv: str | None = None


class ContainerInfo(BaseModel):
    """Detected container runtime for the onboarding execution choice."""

    model_config = ConfigDict(extra="forbid")

    runtime: Literal["docker", "kiri", "podman"] | None = None
    available: bool = False
    version: str | None = None
    rootless: bool | None = None
    compose: str | None = None
    install_command: str | None = None
    error: str | None = None


class RuntimeInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str | None = None
    provider: str | None = None
    base_url: str | None = None
    version: str | None = None
    managed_by_clauseai: bool = True
    reachable: bool | None = None
    error: str | None = None
    execution: Literal["project-local", "containers"] = "project-local"
    container: ContainerInfo | None = None


class ModelsInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis: str | None = None
    fast: str | None = None
    embeddings: str | None = None
    skipped: bool = False


class DefaultsInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depth: Literal["fast", "balanced", "deep"] = "balanced"
    jurisdiction: str = "generic"
    language: str = "en"


class AccessInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["loopback", "local", "lan"] = "loopback"
    auth_required: bool = False
    registration_policy: Literal["bootstrap", "invite", "open", "closed"] = "invite"
    admin_created: bool = False
    tls: bool = False
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])


class OnboardingState(BaseModel):
    """The persisted wizard document; field names follow docs/ONBOARDING.md."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SCHEMA_VERSION
    status: Status = "not_started"
    started_at: str | None = None
    completed_at: str | None = None
    environment: EnvironmentInfo = Field(default_factory=EnvironmentInfo)
    isolation: IsolationInfo = Field(default_factory=IsolationInfo)
    toolchain: ToolchainInfo = Field(default_factory=ToolchainInfo)
    runtime: RuntimeInfo = Field(default_factory=RuntimeInfo)
    models: ModelsInfo = Field(default_factory=ModelsInfo)
    defaults: DefaultsInfo = Field(default_factory=DefaultsInfo)
    access: AccessInfo = Field(default_factory=AccessInfo)
    checks: dict[str, bool] = Field(default_factory=dict)
    steps_completed: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def step_infos(self) -> list[dict[str, Any]]:
        done = set(self.steps_completed)
        return [
            {"id": step, "label": label, "complete": step in done} for step, label in STEP_ORDER
        ]


_SECTIONS: dict[str, type[BaseModel]] = {
    "environment": EnvironmentInfo,
    "isolation": IsolationInfo,
    "toolchain": ToolchainInfo,
    "runtime": RuntimeInfo,
    "models": ModelsInfo,
    "defaults": DefaultsInfo,
    "access": AccessInfo,
}


def _iso_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class OnboardingStore:
    """Load and atomically persist ``onboarding.json``."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @classmethod
    def for_settings(cls, settings: Settings) -> OnboardingStore:
        return cls(settings.paths.data_dir / ONBOARDING_FILE)

    def load(self) -> OnboardingState:
        if not self.path.exists():
            return OnboardingState()
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise OnboardingError(f"cannot read {self.path}: {exc}") from exc
        try:
            return OnboardingState.model_validate_json(raw)
        except ValidationError as exc:
            raise OnboardingError(f"onboarding state is corrupt: {exc}") from exc

    def save(self, state: OnboardingState) -> OnboardingState:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        payload = state.model_dump_json(indent=2) + "\n"
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(self.path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        return state


def start(state: OnboardingState) -> OnboardingState:
    if state.status == "not_started":
        state.status = "in_progress"
    if state.started_at is None:
        state.started_at = _iso_now()
    return state


def apply_step(
    state: OnboardingState,
    step: str,
    values: dict[str, Any] | None = None,
) -> OnboardingState:
    """Validate and persist one wizard step's choices in memory."""
    if step not in STEP_IDS:
        raise InvalidStepError(step)
    values = dict(values or {})
    start(state)

    if step == "smoke":
        checks = values.pop("checks", None)
        if checks is not None:
            if not isinstance(checks, dict):
                raise InvalidStepValues(step, ["checks must be an object"])
            state.checks.update({str(key): bool(value) for key, value in checks.items()})
        notes = values.pop("notes", None)
        if notes:
            state.notes.extend(str(note) for note in notes)
        if values:
            raise InvalidStepValues(step, [f"unknown keys: {', '.join(sorted(values))}"])
        if "smoke" not in state.steps_completed:
            state.steps_completed.append("smoke")
        return state

    section_type = _SECTIONS[step]
    current = getattr(state, step).model_dump()
    merged = {**current, **values}
    try:
        validated = section_type.model_validate(merged)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
        raise InvalidStepValues(step, problems) from exc
    setattr(state, step, validated)
    if step not in state.steps_completed:
        state.steps_completed.append(step)
    return state


def complete(state: OnboardingState) -> OnboardingState:
    missing = [step for step in REQUIRED_STEPS if step not in state.steps_completed]
    if missing:
        raise IncompleteOnboarding(missing)
    state.status = "completed"
    state.completed_at = _iso_now()
    state.started_at = state.started_at or state.completed_at
    return state


def reset(state: OnboardingState) -> OnboardingState:
    """Restart the wizard while preserving previously chosen values."""
    state.status = "in_progress"
    state.completed_at = None
    state.steps_completed = []
    state.started_at = _iso_now()
    return state


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #


def _version(command: str) -> str | None:
    executable = shutil.which(command)
    if not executable:
        return None
    try:
        result = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    output = (result.stdout or result.stderr).strip().splitlines()
    return output[0][:120] if output else None


def _gpu() -> str | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    line = (result.stdout or "").strip().splitlines()
    return line[0][:160] if result.returncode == 0 and line else None


def _ram_gb() -> int | None:
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError):
        return None
    if pages <= 0 or page_size <= 0:
        return None
    return round(pages * page_size / (1024**3))


def _disk_free_gb(root: Path) -> int | None:
    try:
        return round(shutil.disk_usage(root).free / (1024**3))
    except OSError:
        return None


def detect_environment(settings: Settings) -> tuple[EnvironmentInfo, IsolationInfo, ToolchainInfo]:
    root = settings.root.resolve()
    python_version = platform.python_version()
    environment = EnvironmentInfo(
        os=platform.system().lower() or sys.platform,
        arch=platform.machine(),
        hostname=socket.gethostname() or None,
        ram_gb=_ram_gb(),
        cpu_cores=os.cpu_count(),
        gpu=_gpu(),
        disk_free_gb=_disk_free_gb(root),
        python=python_version,
    )
    isolation = IsolationInfo(
        root=str(root),
        data_dir=str(settings.paths.data_dir),
        models_dir=str(root / ".local" / "models"),
        inside_repo=settings.paths.data_dir.is_relative_to(root),
    )
    venv = root / ".venv"
    toolchain = ToolchainInfo(
        python=python_version,
        venv=str(venv) if venv.exists() else None,
        node=_version("node"),
        package_manager="pnpm" if shutil.which("pnpm") else None,
        uv=_version("uv"),
    )
    return environment, isolation, toolchain


def detect_container_runtime(
    root: Path | None = None,
    requested: str | None = None,
) -> ContainerInfo:
    """Run scripts/container/detect.sh and never install anything."""
    script = (root or Path(__file__).resolve().parents[2]) / "scripts" / "container" / "detect.sh"
    install = {
        "docker": "scripts/container/install_runtime.sh --runtime docker --execute",
        "podman": "scripts/container/install_runtime.sh --runtime podman --execute",
        "kiri": "scripts/container/install_runtime.sh --runtime kiri --execute",
    }
    env = dict(os.environ)
    if requested:
        env["CLAUSE_CONTAINER_RUNTIME"] = requested
    try:
        completed = subprocess.run(
            [str(script), "--json"],
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return ContainerInfo(error=f"container detection failed: {exc}")
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return ContainerInfo(error=completed.stderr.strip() or "container detection returned no data")
    runtime = payload.get("runtime")
    info = ContainerInfo(
        runtime=runtime,
        available=bool(runtime),
        version=payload.get("version"),
        rootless=payload.get("rootless"),
        compose=payload.get("compose"),
        error=payload.get("error"),
    )
    if runtime is None:
        name = requested or "docker"
        info.install_command = install.get(name, install["docker"])
    return info


def detect_runtime(settings: Settings) -> RuntimeInfo:
    """Probe the configured analysis provider without leaving the machine."""
    try:
        task = settings.task("analysis")
        provider_config = settings.provider(task.provider)
    except Exception as exc:  # noqa: BLE001 - detection must never raise
        return RuntimeInfo(kind="none", reachable=False, error=str(exc))

    info = RuntimeInfo(
        kind=provider_config.type,
        provider=task.provider,
        base_url=provider_config.base_url,
    )
    try:
        from .llm.factory import build_provider

        provider = build_provider(task.provider, provider_config)
        try:
            status = provider.health()
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()
        info.reachable = status.ok
        info.version = status.version
        info.error = status.error
    except Exception as exc:  # noqa: BLE001
        info.reachable = False
        info.error = str(exc)
    return info


# --------------------------------------------------------------------------- #
# Smoke test
# --------------------------------------------------------------------------- #


class SmokeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document: str
    clauses: int
    risks: int
    missing_clauses: int
    risk_score: int
    risk_level: str
    ai_status: str
    duration_ms: int
    use_llm: bool


def run_smoke_test(
    settings: Settings,
    *,
    router: Any | None = None,
    use_llm: bool = False,
) -> SmokeResult:
    """Analyze the bundled sample NDA; rules-only unless ``use_llm`` is set."""
    started = datetime.now(UTC)
    candidates = [
        settings.root / SAMPLE_DOCUMENT,
        Path(__file__).resolve().parents[2] / SAMPLE_DOCUMENT,
    ]
    sample = next((path for path in candidates if path.is_file()), candidates[0])
    try:
        data = sample.read_bytes()
    except OSError as exc:
        raise OnboardingError(f"bundled sample document is missing: {sample}") from exc
    options = AnalysisOptions(
        use_llm=use_llm,
        depth=AnalysisOptions().depth,
    )
    report = analyze_bytes(
        data,
        sample.name,
        options,
        router=router if use_llm else None,
        analysis_id=f"onb_{uuid.uuid4().hex[:12]}",
    )
    elapsed = int((datetime.now(UTC) - started).total_seconds() * 1000)
    return SmokeResult(
        document=report.document.filename,
        clauses=len(report.clauses),
        risks=len(report.risks),
        missing_clauses=len(report.missing_clauses),
        risk_score=report.risk_score.overall,
        risk_level=report.risk_score.level,
        ai_status=report.ai_analysis.status,
        duration_ms=elapsed,
        use_llm=use_llm,
    )


__all__ = [
    "AccessInfo",
    "ContainerInfo",
    "DefaultsInfo",
    "EnvironmentInfo",
    "IncompleteOnboarding",
    "InvalidStepError",
    "InvalidStepValues",
    "IsolationInfo",
    "ModelsInfo",
    "OnboardingError",
    "OnboardingState",
    "OnboardingStore",
    "REQUIRED_STEPS",
    "RuntimeInfo",
    "SCHEMA_VERSION",
    "STEP_IDS",
    "STEP_LABELS",
    "STEP_ORDER",
    "SmokeResult",
    "ToolchainInfo",
    "apply_step",
    "complete",
    "detect_container_runtime",
    "detect_environment",
    "detect_runtime",
    "reset",
    "run_smoke_test",
    "start",
]
