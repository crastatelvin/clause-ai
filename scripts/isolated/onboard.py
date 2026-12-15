"""Resumable, skippable CLI onboarding over the shared onboarding state.

`onboard.sh` is the user-facing entry point; this module does the work so that
`--json`, resumability, and error messages are testable. It never installs
anything system-wide and never contacts a non-loopback host except the model
pull from the configured local provider.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

from clauseai.config import load_settings  # noqa: E402
from clauseai.onboarding import (  # noqa: E402
    IncompleteOnboarding,
    OnboardingError,
    OnboardingStore,
    apply_step,
    complete,
    detect_environment,
    detect_runtime,
    run_smoke_test,
)

MIN_DISK_GB = 2.0
MODEL_DISK_GB = 5.0


class OnboardFailure(Exception):
    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


def _say(message: str, *, json_mode: bool, err: bool = False) -> None:
    if not json_mode:
        print(message, file=sys.stderr if err else sys.stdout)


def _provider_health(settings: Any) -> tuple[bool, str]:
    info = detect_runtime(settings)
    detail = info.version or info.error or "unknown"
    return bool(info.reachable), detail


def _api_version(base_url: str) -> str | None:
    try:
        with urllib.request.urlopen(f"{base_url}/api/version", timeout=2) as response:
            payload = json.loads(response.read().decode())
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return None
    return str(payload.get("version") or "running")


def _local_models(base_url: str) -> set[str]:
    try:
        with urllib.request.urlopen(f"{base_url}/api/tags", timeout=3) as response:
            payload = json.loads(response.read().decode())
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return set()
    return {str(item.get("name", "")) for item in payload.get("models", [])}


def _pull(base_url: str, model: str, *, json_mode: bool) -> None:
    """Stream a model pull with progress on stderr."""
    request = urllib.request.Request(
        f"{base_url}/api/pull",
        data=json.dumps({"model": model, "stream": True}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=3600) as response:
        for line in response:
            if json_mode:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("error"):
                raise OnboardFailure(f"model pull failed: {event['error']}")
            status = event.get("status")
            if status:
                total = event.get("total") or 0
                completed = event.get("completed") or 0
                if total:
                    pct = int(completed * 100 / total)
                    print(f"\r[model] {status} {pct:3d}%", end="", file=sys.stderr)
                else:
                    print(f"\r[model] {status}", end="", file=sys.stderr)
        if not json_mode:
            print(file=sys.stderr)


def _ensure_provider(settings: Any, runtime: str, *, json_mode: bool, offline: bool) -> dict[str, Any]:
    info = detect_runtime(settings)
    base_url = str(settings.provider(settings.task("analysis").provider).base_url or "")
    reachable = bool(info.reachable)
    if runtime == "none":
        return {"kind": "none", "reachable": False, "version": None, "model": None}
    if runtime == "external":
        if not reachable:
            raise OnboardFailure(
                "the external provider is not reachable",
                hint="start it first or use --runtime ollama",
            )
        return {
            "kind": info.kind,
            "reachable": True,
            "version": info.version,
            "model": settings.task("analysis").model,
        }

    if not reachable and not offline:
        _say("[..] starting the local provider", json_mode=json_mode)
        subprocess.run(
            [str(ROOT / "scripts" / "isolated" / "start.sh"), "provider"],
            check=False,
            capture_output=json_mode,
        )
        for _ in range(20):
            info = detect_runtime(settings)
            if info.reachable:
                break
            time.sleep(1)
        reachable = bool(info.reachable)

    if not reachable:
        message = "no local model provider is reachable"
        hint = "run `make provider` (or install it with scripts/isolated/install_ollama.sh); rules-only analysis still works"
        if runtime == "ollama" and not offline:
            raise OnboardFailure(message, hint=hint)
        _say(f"[warn] {message}; continuing rules-only", json_mode=json_mode, err=True)
        return {"kind": info.kind or "none", "reachable": False, "version": None, "model": None}

    model = settings.task("analysis").model
    installed = _local_models(base_url)
    if not any(name.split(":")[0] == model.split(":")[0] for name in installed):
        disk_gb = shutil.disk_usage(ROOT).free / 1024**3
        if offline:
            _say(
                f"[warn] model {model} is not installed; --offline skips the pull",
                json_mode=json_mode,
                err=True,
            )
        elif disk_gb < MODEL_DISK_GB:
            _say(
                f"[warn] only {disk_gb:.1f} GB free; skipping the {model} pull "
                f"(needs about {MODEL_DISK_GB:.0f} GB)",
                json_mode=json_mode,
                err=True,
            )
        else:
            _say(f"[..] pulling {model} (this can take several minutes)", json_mode=json_mode)
            try:
                _pull(base_url, model, json_mode=json_mode)
            except (urllib.error.URLError, OSError) as exc:
                raise OnboardFailure(
                    f"could not download {model}: {exc}",
                    hint="check the local provider and network, then rerun; rules-only still works",
                ) from exc
    return {
        "kind": info.kind,
        "reachable": True,
        "version": _api_version(base_url) if info.kind == "ollama" else info.version,
        "model": model,
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    settings = load_settings(ROOT)
    store = OnboardingStore.for_settings(settings)
    state = store.load()

    if state.status == "completed" and not args.force:
        _say("[ok] onboarding is already complete; use --force to rerun", json_mode=args.json)
        return {"status": "completed", "steps": state.steps_completed}

    if args.skip_tools:
        pass
    elif not (ROOT / ".venv" / "bin" / "python").exists():
        if args.dry_run:
            _say("[dry] would bootstrap the project-local toolchain", json_mode=args.json)
        else:
            result = subprocess.run(
                [str(ROOT / "scripts" / "isolated" / "bootstrap_tools.sh")],
                capture_output=args.json,
            )
            if result.returncode != 0:
                raise OnboardFailure(
                    "the project-local toolchain could not be installed",
                    hint="check network access and rerun scripts/isolated/bootstrap_tools.sh",
                )

    env, isolation, toolchain = detect_environment(settings)
    apply_step(state, "environment", env.model_dump())
    apply_step(state, "isolation", isolation.model_dump())
    apply_step(state, "toolchain", toolchain.model_dump())
    _say("[ok] environment and toolchain detected", json_mode=args.json)

    runtime_name = args.runtime
    runtime = _ensure_provider(
        settings, runtime_name, json_mode=args.json, offline=args.offline
    )
    apply_step(
        state,
        "runtime",
        {
            "kind": runtime["kind"],
            "provider": settings.task("analysis").provider,
            "base_url": settings.provider(settings.task("analysis").provider).base_url,
            "version": runtime["version"],
            "reachable": runtime["reachable"],
        },
    )
    _say(
        f"[ok] runtime: {runtime['kind']} ({'reachable' if runtime['reachable'] else 'offline'})",
        json_mode=args.json,
    )

    apply_step(
        state,
        "models",
        {
            "analysis": runtime["model"] or "",
            "fast": settings.task("fast").model if "fast" in settings.models.tasks else None,
            "embeddings": settings.task("embeddings").model,
            "skipped": runtime["model"] is None,
        },
    )
    apply_step(state, "defaults", {"depth": settings.app.analysis.depth, "jurisdiction": "generic", "language": settings.app.analysis.language})
    access = settings.app.access
    apply_step(
        state,
        "access",
        {
            "mode": access.mode,
            "auth_required": access.auth_required,
            "registration_policy": access.registration_policy,
            "tls": access.tls.enabled,
            "allowed_hosts": access.allowed_hosts,
        },
    )
    _say("[ok] defaults and access recorded", json_mode=args.json)

    smoke = run_smoke_test(settings, use_llm=False)
    checks = {"smoke_rules": True, "provider_health": runtime["reachable"]}
    notes: list[str] = []
    if not args.skip_llm_smoke and runtime["reachable"] and runtime["model"]:
        try:
            llm_smoke = run_smoke_test(settings, use_llm=True)
            checks["smoke_llm"] = True
            notes.append(f"LLM smoke: {llm_smoke.duration_ms} ms")
        except Exception as exc:  # noqa: BLE001 - a slow model must not fail setup
            checks["smoke_llm"] = False
            notes.append(f"LLM smoke failed: {exc}")
    else:
        checks["smoke_llm"] = False
    apply_step(state, "smoke", {"checks": checks, "notes": notes})
    _say(
        f"[ok] smoke: {smoke.risks} findings, score {smoke.risk_score} ({smoke.risk_level})",
        json_mode=args.json,
    )

    state = complete(state)
    store.save(state)
    _say("[ok] onboarding complete", json_mode=args.json)
    return {
        "status": "completed",
        "steps": state.steps_completed,
        "runtime": runtime,
        "smoke": smoke.model_dump(),
        "notes": notes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="onboard.sh",
        description="Resumable local setup: toolchain, provider, model, smoke test.",
    )
    parser.add_argument("--yes", action="store_true", help="non-interactive")
    parser.add_argument("--json", action="store_true", help="machine-readable envelope")
    parser.add_argument("--dry-run", action="store_true", help="print what would happen")
    parser.add_argument("--force", action="store_true", help="rerun after completion")
    parser.add_argument("--skip-tools", action="store_true", help="skip toolchain bootstrap")
    parser.add_argument("--skip-llm-smoke", action="store_true")
    parser.add_argument("--offline", action="store_true", help="skip provider start and model pull")
    parser.add_argument(
        "--runtime",
        choices=["auto", "ollama", "llamacpp", "external", "none"],
        default="auto",
    )
    args = parser.parse_args(argv)
    runtime = args.runtime
    if runtime == "auto":
        try:
            settings = load_settings(ROOT)
            runtime = "ollama" if settings.task("analysis").provider == "ollama" else "external"
        except Exception:  # noqa: BLE001
            runtime = "none"
    args.runtime = runtime

    try:
        if args.dry_run:
            data = {
                "status": "dry-run",
                "runtime": runtime,
                "offline": args.offline,
                "skip_tools": args.skip_tools,
            }
            _say("[dry] would detect toolchain, runtime, models, and run the smoke test", json_mode=args.json)
        else:
            data = run(args)
    except OnboardFailure as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": {"message": exc.message, "hint": exc.hint}}))
        else:
            print(f"[fail] {exc.message}", file=sys.stderr)
            if exc.hint:
                print(f"       {exc.hint}", file=sys.stderr)
        return 1
    except (OnboardingError, IncompleteOnboarding) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": {"message": str(exc)}}))
        else:
            print(f"[fail] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps({"ok": True, "data": data}, default=str))
    else:
        print("Next: make dev   # API on 127.0.0.1:8000, web on 127.0.0.1:5173")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
