"""Versioned prompt templates with a content hash.

Templates live next to this module as ``<name>_v<version>.md``. Each file has
YAML front matter with ``name``, ``version``, ``required`` placeholders, and the
``system`` message; the body is the user message. Loading validates that the
declared placeholders and the ones in the body agree, so a template edit that
forgets to declare a variable fails immediately instead of rendering a literal
``{{document}}`` into a prompt.

``prompt_version`` hashes the loaded text. A report records that hash in its
provenance, so a stored analysis can always be traced to the exact prompt that
produced it, even after the template changes.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..errors import ClauseAIError
from ..llm.base import Message

PROMPT_DIR = Path(__file__).resolve().parent
FILENAME_PATTERN = re.compile(r"^(?P<name>[a-z0-9_]+)_v(?P<version>\d+)\.md$")
PLACEHOLDER = re.compile(r"\{\{([a-z_][a-z0-9_]*)\}\}")


class PromptError(ClauseAIError):
    """A prompt template is missing, malformed, or rendered with wrong inputs."""

    code = "prompt_error"
    http_status = 500


@dataclass(frozen=True, slots=True)
class Prompt:
    name: str
    version: int
    system: str
    user: str
    required: tuple[str, ...]
    digest: str

    @property
    def version_label(self) -> str:
        return f"{self.name}_v{self.version}"

    def render(self, values: Mapping[str, Any]) -> RenderedPrompt:
        missing = [key for key in self.required if key not in values]
        if missing:
            raise PromptError(
                f"prompt {self.version_label} is missing values: {', '.join(missing)}"
            )
        unknown = sorted(set(values) - set(self.required))
        if unknown:
            raise PromptError(
                f"prompt {self.version_label} got unknown values: {', '.join(unknown)}"
            )
        user = PLACEHOLDER.sub(lambda match: str(values[match.group(1)]), self.user)
        return RenderedPrompt(
            name=self.name,
            version=self.version,
            digest=self.digest,
            system=self.system.strip(),
            user=user.strip(),
        )


@dataclass(frozen=True, slots=True)
class RenderedPrompt:
    name: str
    version: int
    digest: str
    system: str
    user: str

    def messages(self) -> list[Message]:
        return [
            Message(role="system", content=self.system),
            Message(role="user", content=self.user),
        ]


class PromptRegistry:
    """Loads every template in a directory and resolves the newest version."""

    def __init__(self, directory: Path | str | None = None) -> None:
        self.directory = Path(directory) if directory is not None else PROMPT_DIR
        self._prompts: dict[str, dict[int, Prompt]] = {}
        self.reload()

    def reload(self) -> None:
        prompts: dict[str, dict[int, Prompt]] = {}
        if not self.directory.is_dir():
            raise PromptError(f"prompt directory does not exist: {self.directory}")
        for path in sorted(self.directory.glob("*.md")):
            match = FILENAME_PATTERN.match(path.name)
            if match is None:
                continue
            prompt = _load_prompt(path, match.group("name"), int(match.group("version")))
            versions = prompts.setdefault(prompt.name, {})
            if prompt.version in versions:
                raise PromptError(f"duplicate prompt {prompt.version_label}")
            versions[prompt.version] = prompt
        if not prompts:
            raise PromptError(f"no prompt templates found in {self.directory}")
        self._prompts = prompts

    def get(self, name: str, version: int | None = None) -> Prompt:
        versions = self._prompts.get(name)
        if not versions:
            raise PromptError(f"unknown prompt '{name}'")
        if version is None:
            version = max(versions)
        try:
            return versions[version]
        except KeyError as exc:
            raise PromptError(f"unknown prompt version {name}_v{version}") from exc

    def names(self) -> list[str]:
        return sorted(self._prompts)

    def digest(self) -> str:
        """SHA-256 over every loaded template, stable across processes."""
        hasher = hashlib.sha256()
        for name in sorted(self._prompts):
            for version in sorted(self._prompts[name]):
                prompt = self._prompts[name][version]
                hasher.update(prompt.name.encode())
                hasher.update(b"\x00")
                hasher.update(str(prompt.version).encode())
                hasher.update(b"\x00")
                hasher.update(prompt.system.encode())
                hasher.update(b"\x00")
                hasher.update(prompt.user.encode())
                hasher.update(b"\x00")
        return hasher.hexdigest()

    def version_string(self) -> str:
        newest = max(
            prompt.version for versions in self._prompts.values() for prompt in versions.values()
        )
        return f"v{newest}-{self.digest()[:12]}"

    def render(self, name: str, /, **values: Any) -> RenderedPrompt:
        return self.get(name).render(values)


def _load_prompt(path: Path, name: str, version: int) -> Prompt:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:  # pragma: no cover - directory was just scanned
        raise PromptError(f"cannot read prompt {path.name}: {exc}") from exc

    meta, body = _split_front_matter(raw, path)
    if meta.get("name") != name:
        raise PromptError(f"{path.name} declares name {meta.get('name')!r}, expected {name!r}")
    if meta.get("version") != version:
        raise PromptError(
            f"{path.name} declares version {meta.get('version')!r}, expected {version}"
        )
    system = meta.get("system")
    if not isinstance(system, str) or not system.strip():
        raise PromptError(f"{path.name} has no system prompt")

    required_raw = meta.get("required") or []
    if not isinstance(required_raw, list) or not all(
        isinstance(item, str) for item in required_raw
    ):
        raise PromptError(f"{path.name} has an invalid 'required' list")
    required = tuple(required_raw)

    placeholders = set(PLACEHOLDER.findall(body))
    declared = set(required)
    if placeholders != declared:
        missing = sorted(placeholders - declared)
        unused = sorted(declared - placeholders)
        raise PromptError(
            f"{path.name} placeholder mismatch "
            f"(undeclared: {missing or 'none'}, unused: {unused or 'none'})"
        )

    digest = hashlib.sha256(
        "\x00".join([name, str(version), system.strip(), body.strip()]).encode()
    ).hexdigest()
    return Prompt(
        name=name,
        version=version,
        system=system.strip(),
        user=body.strip(),
        required=required,
        digest=digest,
    )


def _split_front_matter(raw: str, path: Path) -> tuple[dict[str, Any], str]:
    if not raw.startswith("---\n"):
        raise PromptError(f"{path.name} does not start with YAML front matter")
    end = raw.find("\n---\n", 4)
    if end < 0:
        raise PromptError(f"{path.name} has unterminated front matter")
    header = raw[4:end]
    body = raw[end + len("\n---\n") :]
    try:
        meta = yaml.safe_load(header)
    except yaml.YAMLError as exc:
        raise PromptError(f"{path.name} has invalid YAML front matter: {exc}") from exc
    if not isinstance(meta, dict):
        raise PromptError(f"{path.name} front matter must be a mapping")
    if not body.strip():
        raise PromptError(f"{path.name} has an empty user prompt")
    return meta, body


def schema_block(schema: Mapping[str, Any]) -> str:
    """Render a JSON schema deterministically for insertion into a prompt."""
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False)


_registry: PromptRegistry | None = None


def default_registry() -> PromptRegistry:
    global _registry
    if _registry is None:
        _registry = PromptRegistry()
    return _registry


def prompt_version() -> str:
    return default_registry().version_string()


__all__ = [
    "FILENAME_PATTERN",
    "PLACEHOLDER",
    "PROMPT_DIR",
    "Prompt",
    "PromptError",
    "PromptRegistry",
    "RenderedPrompt",
    "default_registry",
    "prompt_version",
    "schema_block",
]
