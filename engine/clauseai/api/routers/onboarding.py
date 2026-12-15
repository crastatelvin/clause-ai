"""First-run onboarding: status, detection, steps, completion, smoke test."""

from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import text

from ...onboarding import (
    ContainerInfo,
    IncompleteOnboarding,
    InvalidStepError,
    InvalidStepValues,
    OnboardingError,
    OnboardingState,
    OnboardingStore,
    SmokeResult,
    apply_step,
    complete,
    detect_container_runtime,
    detect_environment,
    detect_runtime,
    reset,
    run_smoke_test,
    start,
)
from ..deps import AdminOrLoopbackDep, CsrfAuthDep, DatabaseDep, RouterDep, SettingsDep
from ..errors import ApiError
from ..schemas import (
    OnboardingCompleteOut,
    OnboardingSmokeIn,
    OnboardingStatusOut,
    OnboardingStepIn,
)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def _store(settings: SettingsDep) -> OnboardingStore:
    return OnboardingStore.for_settings(settings)


def _status(state: OnboardingState) -> OnboardingStatusOut:
    return OnboardingStatusOut(
        status=state.status,
        steps=state.step_infos(),  # type: ignore[arg-type]
        state=state.model_dump(mode="json"),
    )


@router.get("/status", response_model=OnboardingStatusOut)
def onboarding_status(
    settings: SettingsDep,
    _: AdminOrLoopbackDep,
) -> OnboardingStatusOut:
    return _status(_store(settings).load())


@router.post("/detect", response_model=OnboardingStatusOut)
def onboarding_detect(
    settings: SettingsDep,
    database: DatabaseDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> OnboardingStatusOut:
    store = _store(settings)
    state = start(store.load())

    environment, isolation, toolchain = detect_environment(settings)
    state.environment = environment
    state.isolation = isolation
    state.toolchain = toolchain
    for step in ("environment", "isolation", "toolchain"):
        if step not in state.steps_completed:
            state.steps_completed.append(step)

    runtime = detect_runtime(settings)
    if state.runtime.kind is None:
        state.runtime = runtime
    else:
        state.runtime.reachable = runtime.reachable
        state.runtime.version = runtime.version
        state.runtime.error = runtime.error

    try:
        with database.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        state.checks["database"] = True
    except Exception:  # noqa: BLE001 - detection is diagnostic
        state.checks["database"] = False
    state.checks["provider_health"] = bool(runtime.reachable)
    store.save(state)
    return _status(state)


@router.get("/containers", response_model=ContainerInfo)
def onboarding_containers(
    settings: SettingsDep,
    _: AdminOrLoopbackDep,
    runtime: str | None = Query(default=None),
) -> ContainerInfo:
    """Detect Docker, Kiri, or Podman without installing anything."""
    if runtime not in (None, "docker", "kiri", "podman"):
        raise ApiError(422, "VALIDATION_ERROR", f"unknown container runtime: {runtime}")
    return detect_container_runtime(None, runtime)


@router.post("/step", response_model=OnboardingStatusOut)
def onboarding_step(
    payload: OnboardingStepIn,
    settings: SettingsDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> OnboardingStatusOut:
    store = _store(settings)
    state = store.load()
    try:
        apply_step(state, payload.step, payload.values)
    except InvalidStepError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
    except InvalidStepValues as exc:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            str(exc),
            details={"step": exc.step, "problems": exc.problems},
        ) from exc
    store.save(state)
    return _status(state)


@router.post("/complete", response_model=OnboardingCompleteOut)
def onboarding_complete(
    settings: SettingsDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> OnboardingCompleteOut:
    store = _store(settings)
    try:
        state = complete(store.load())
    except IncompleteOnboarding as exc:
        raise ApiError(
            409,
            "ONBOARDING_INCOMPLETE",
            str(exc),
            details={"missing": exc.missing},
        ) from exc
    store.save(state)
    return OnboardingCompleteOut(
        status=state.status,
        completed_at=state.completed_at,
        state=state.model_dump(mode="json"),
    )


@router.post("/reset", response_model=OnboardingStatusOut)
def onboarding_reset(
    settings: SettingsDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> OnboardingStatusOut:
    store = _store(settings)
    state = reset(store.load())
    store.save(state)
    return _status(state)


@router.post("/smoke-test", response_model=SmokeResult)
def onboarding_smoke_test(
    payload: OnboardingSmokeIn,
    settings: SettingsDep,
    router_: RouterDep,
    _: AdminOrLoopbackDep,
    __: CsrfAuthDep,
) -> SmokeResult:
    try:
        result = run_smoke_test(settings, router=router_, use_llm=payload.use_llm)
    except OnboardingError as exc:
        raise ApiError(409, "ONBOARDING_SMOKE_FAILED", str(exc)) from exc

    store = _store(settings)
    state = start(store.load())
    state.checks["smoke_rules"] = result.risks >= 0
    state.checks["smoke_llm"] = result.use_llm and result.ai_status == "ok"
    try:
        apply_step(
            state,
            "smoke",
            {
                "checks": {
                    "smoke_rules": state.checks["smoke_rules"],
                    "smoke_llm": state.checks["smoke_llm"],
                }
            },
        )
    except (InvalidStepError, InvalidStepValues) as exc:  # pragma: no cover - internal
        raise ApiError(500, "INTERNAL_ERROR", str(exc)) from exc
    store.save(state)
    return result


__all__ = ["router"]
