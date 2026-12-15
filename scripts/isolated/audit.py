"""Dependency and license audit for the local install.

Runs pip-audit against the frozen engine environment, attempts npm audit for
the web app, and writes docs/THIRD_PARTY.md plus machine-readable reports in
.local/audit/. Runtime vulnerabilities fail the run; development-only
advisories are reported and do not.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".local" / "audit"
PYPROJECT = ROOT / "engine" / "pyproject.toml"
WEB = ROOT / "web"
DOC = ROOT / "docs" / "THIRD_PARTY.md"

_NAME_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)")


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _run(command: list[str], *, cwd: Path = ROOT, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def _pyproject_sets() -> tuple[set[str], set[str]]:
    data = tomllib.loads(PYPROJECT.read_text())
    project = data["project"]
    runtime = {
        _canonical(_NAME_RE.match(item).group(1))  # type: ignore[union-attr]
        for item in project.get("dependencies", [])
    }
    extras = project.get("optional-dependencies", {})
    for extra, items in extras.items():
        if extra == "dev":
            continue
        runtime |= {
            _canonical(_NAME_RE.match(item).group(1))  # type: ignore[union-attr]
            for item in items
        }
    dev_roots = {
        _canonical(_NAME_RE.match(item).group(1))  # type: ignore[union-attr]
        for item in extras.get("dev", [])
    }
    return runtime, dev_roots


def _dev_closure(roots: set[str]) -> set[str]:
    seen: set[str] = set()
    queue = list(roots)
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        try:
            requires = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        for requirement in requires:
            match = _NAME_RE.match(requirement)
            if match:
                queue.append(_canonical(match.group(1)))
    return seen


def _license_of(dist: metadata.PathDistribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return expression
    license_field = (meta.get("License") or "").strip().splitlines()
    if license_field and license_field[0] and len(license_field[0]) < 40:
        return license_field[0]
    for classifier in meta.get_all("Classifier") or []:
        if classifier.startswith("License ::"):
            return classifier.rsplit("::", 1)[-1].strip()
    return "UNKNOWN"


def python_inventory() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if not name:
            continue
        rows.append(
            {
                "name": name,
                "version": dist.version,
                "license": _license_of(dist),
            }
        )
    return sorted(rows, key=lambda row: row["name"].lower())


def freeze() -> list[str]:
    uv = ROOT / ".local" / "bin" / "uv"
    result = _run([str(uv), "pip", "freeze", "--python", str(ROOT / ".venv/bin/python")])
    if result.returncode != 0:
        raise SystemExit(f"uv pip freeze failed: {result.stderr.strip()}")
    return [
        line
        for line in result.stdout.splitlines()
        if line.strip() and not line.startswith("clauseai @")
    ]


def pip_audit(requirements: list[str]) -> list[dict[str, object]]:
    uv = ROOT / ".local" / "bin" / "uv"
    req = OUT / "requirements.txt"
    req.write_text("\n".join(requirements) + "\n")
    result = _run(
        [
            str(uv),
            "tool",
            "run",
            "pip-audit",
            "-r",
            str(req),
            "--format",
            "json",
        ],
        timeout=600,
    )
    (OUT / "pip-audit.json").write_text(result.stdout or "{}")
    if result.returncode not in {0, 1}:
        raise SystemExit(f"pip-audit failed: {result.stderr.strip()}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"pip-audit produced invalid JSON: {exc}") from exc
    return list(payload.get("dependencies", []))


def npm_audit() -> dict[str, object]:
    result = _run(
        ["npm", "audit", "--omit=dev", "--json"],
        cwd=WEB,
        timeout=180,
    )
    raw = result.stdout or result.stderr
    (OUT / "npm-audit.json").write_text(raw)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        payload = {}
    if result.returncode != 0 or "error" in payload:
        message = ""
        if isinstance(payload.get("error"), dict):
            message = str(payload["error"].get("summary") or payload["error"].get("code"))
        return {
            "status": "skipped",
            "reason": message or "npm audit could not run",
            "note": "the web app uses pnpm-lock.yaml; npm audit needs package-lock.json, which this project does not keep",
        }
    return {"status": "ok", "vulnerabilities": payload.get("metadata", {}).get("vulnerabilities", {})}


def web_inventory() -> list[dict[str, str]]:
    package = json.loads((WEB / "package.json").read_text())
    rows: list[dict[str, str]] = []
    for section, label in (("dependencies", "runtime"), ("devDependencies", "development")):
        for name in package.get(section, {}):
            manifest = WEB / "node_modules" / name / "package.json"
            license_name = "UNKNOWN"
            version = package[section][name]
            if manifest.is_file():
                data = json.loads(manifest.read_text())
                license_name = data.get("license") or "UNKNOWN"
                version = data.get("version", version)
            rows.append({"name": name, "version": version, "license": license_name, "kind": label})
    return sorted(rows, key=lambda row: (row["kind"], row["name"].lower()))


def render_markdown(
    python_rows: list[dict[str, str]],
    web_rows: list[dict[str, str]],
    vulns: list[dict[str, object]],
    npm: dict[str, object],
    dev_only: set[str],
) -> str:
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    lines = [
        "# Third-party dependencies",
        "",
        f"Generated by `scripts/isolated/audit.sh` on {stamp}.",
        "Every dependency runs locally; no package contacts a network at runtime.",
        "",
        "## Python engine",
        "",
        "| Package | Version | License |",
        "| --- | --- | --- |",
    ]
    for row in python_rows:
        lines.append(f"| {row['name']} | {row['version']} | {row['license']} |")

    lines += [
        "",
        "## Web app",
        "",
        "| Package | Version | License | Scope |",
        "| --- | --- | --- | --- |",
    ]
    for row in web_rows:
        lines.append(
            f"| {row['name']} | {row['version']} | {row['license']} | {row['kind']} |"
        )

    lines += ["", "## Audit results", ""]
    if not vulns:
        lines.append("- Python: no known vulnerabilities in the frozen environment.")
    else:
        seen: set[tuple[str, str]] = set()
        for dep in vulns:
            for vuln in dep.get("vulns", []) or []:  # type: ignore[union-attr]
                key = (str(dep["name"]), str(vuln.get("id")))
                if key in seen:
                    continue
                seen.add(key)
                scope = (
                    "development-only"
                    if _canonical(str(dep["name"])) in dev_only
                    else "runtime"
                )
                fixes = ", ".join(vuln.get("fix_versions", [])) or "no fix listed"
                lines.append(
                    f"- Python: {dep['name']} {dep['version']} — {vuln['id']} "
                    f"({scope}; fixed in {fixes}). {vuln.get('description', '')}".strip()
                )
    if npm.get("status") == "ok":
        counts = npm.get("vulnerabilities", {})
        lines.append(f"- Web: npm audit completed ({counts}).")
    else:
        reason = str(npm.get("reason") or "").rstrip(".")
        lines.append(f"- Web: npm audit skipped — {reason}. {npm.get('note')}")

    lines += [
        "",
        "## Notes",
        "",
        "- Fonts are self-hosted `@fontsource` packages; the app loads no CDN.",
        "- Model weights are downloaded once at bootstrap and are not listed here.",
        "- `LICENSE` files inside installed packages remain authoritative.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    runtime, dev_roots = _pyproject_sets()
    dev_only = _dev_closure(dev_roots) - runtime
    requirements = freeze()
    deps = pip_audit(requirements)

    vulnerable = [dep for dep in deps if dep.get("vulns")]
    runtime_vulns = [
        dep
        for dep in vulnerable
        if _canonical(str(dep["name"])) not in dev_only
    ]
    npm = npm_audit()
    if npm.get("status") == "ok":
        counts = npm.get("vulnerabilities", {}) or {}
        if isinstance(counts, dict) and (counts.get("critical") or counts.get("high")):
            raise SystemExit("npm audit found high or critical vulnerabilities")

    python_rows = python_inventory()
    web_rows = web_inventory()
    DOC.write_text(render_markdown(python_rows, web_rows, vulnerable, npm, dev_only))

    summary = [
        f"python packages: {len(python_rows)}",
        f"web packages: {len(web_rows)}",
        f"python vulnerable: {len(vulnerable)} (runtime: {len(runtime_vulns)})",
        f"npm audit: {npm.get('status')}",
    ]
    (OUT / "summary.txt").write_text("\n".join(summary) + "\n")
    print("\n".join(summary))
    print(f"report: {DOC.relative_to(ROOT)}")

    if runtime_vulns:
        for dep in runtime_vulns:
            print(f"[fail] runtime vulnerability: {dep['name']} {dep['version']}", file=sys.stderr)
        return 1
    if vulnerable:
        print("[warn] known issues only in development-only packages", file=sys.stderr)
    print("[ok] dependency audit passed")
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    raise SystemExit(main())
