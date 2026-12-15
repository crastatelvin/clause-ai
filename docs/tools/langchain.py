"""LangChain adapter for the ClauseAI tool schemas.

The canonical schemas live in ``openai_tools.json``; this module turns them into
Pydantic argument models and, when ``langchain-core`` is installed, into
``StructuredTool`` instances. Nothing here imports LangChain at module import
time, so the schemas stay usable in a bare environment.

Usage::

    from langchain import build_tools

    def execute(name: str, arguments: dict) -> dict:
        # route to the MCP server, the CLI, or your own API client
        ...

    tools = build_tools(execute)
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, create_model

SCHEMA_PATH = Path(__file__).with_name("openai_tools.json")
Executor = Callable[[str, dict[str, Any]], Any]

_PYTHON_TYPES = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": dict,
    "array": list,
}


def tool_specs() -> list[dict[str, Any]]:
    """The eight tool specs in OpenAI function-calling form."""
    raw = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return [item["function"] for item in raw]


def schema_for(name: str) -> dict[str, Any]:
    for spec in tool_specs():
        if spec["name"] == name:
            parameters: dict[str, Any] = spec["parameters"]
            return parameters
    raise KeyError(f"unknown tool: {name}")


def argument_models() -> dict[str, type[BaseModel]]:
    """One Pydantic model per tool, derived from the JSON schema."""
    models: dict[str, type[BaseModel]] = {}
    for spec in tool_specs():
        parameters = spec["parameters"]
        required = set(parameters.get("required", []))
        fields: dict[str, Any] = {}
        for field, definition in parameters.get("properties", {}).items():
            annotation = _PYTHON_TYPES.get(definition.get("type", "string"), Any)
            default = definition.get("default", ...)
            if field in required and default is ...:
                fields[field] = (annotation, ...)
            else:
                fields[field] = (annotation | None, default if default is not ... else None)
        models[spec["name"]] = create_model(f"{spec['name']}Args", **fields)
    return models


def build_tools(executor: Executor) -> list[Any]:
    """Build ``StructuredTool`` objects, or explain how to install the extra."""
    try:
        from langchain_core.tools import StructuredTool
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise RuntimeError(
            "build_tools needs langchain-core. Install it with "
            "`pip install langchain-core`, or use tool_specs()/argument_models() "
            "with your own framework."
        ) from exc

    models = argument_models()
    tools: list[Any] = []
    for spec in tool_specs():
        name = spec["name"]
        arguments_model = models[name]

        def call(_name: str = name, **kwargs: Any) -> Any:
            return executor(_name, kwargs)

        tools.append(
            StructuredTool.from_function(
                func=call,
                name=name,
                description=spec["description"],
                args_schema=arguments_model,
            )
        )
    return tools


__all__ = ["Executor", "argument_models", "build_tools", "schema_for", "tool_specs"]
