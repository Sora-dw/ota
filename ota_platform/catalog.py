from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .models import CommandDefinition, CommandParamSpec, model_to_dict

FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)


def _parse_command_markdown(text: str, source_path: str | None = None) -> CommandDefinition:
    match = FRONT_MATTER_RE.match(text.strip())
    if not match:
        raise ValueError("Markdown command file must start with YAML front matter")

    front_matter = yaml.safe_load(match.group(1)) or {}
    body = match.group(2).strip()

    params = {}
    raw_params = front_matter.pop("params", {}) or {}
    for name, spec in raw_params.items():
        if isinstance(spec, dict):
            params[name] = CommandParamSpec(
                type=str(spec.get("type", "string")),
                default=spec.get("default"),
                desc=str(spec.get("desc", "")),
                required=bool(spec.get("required", False)),
                choices=list(spec.get("choices", []) or []),
            )
        else:
            params[name] = CommandParamSpec(default=spec)

    command_id = str(front_matter.get("id") or (Path(source_path).stem if source_path else "command"))
    name = str(front_matter.get("name") or command_id)
    command = str(front_matter.get("command") or "")
    description = str(front_matter.get("description") or front_matter.get("desc") or "")
    category = str(front_matter.get("category") or "general")
    metadata = {k: v for k, v in front_matter.items() if k not in {"id", "name", "command", "description", "desc", "category"}}

    return CommandDefinition(
        id=command_id,
        name=name,
        command=command,
        params=params,
        description=description,
        category=category,
        doc=body,
        source_path=source_path,
        metadata=metadata,
    )


def command_from_mapping(data: dict[str, Any], source_path: str | None = None, doc: str = "") -> CommandDefinition:
    params = {}
    raw_params = data.get("params", {}) or {}
    for name, spec in raw_params.items():
        if isinstance(spec, dict):
            params[name] = CommandParamSpec(
                type=str(spec.get("type", "string")),
                default=spec.get("default"),
                desc=str(spec.get("desc", "")),
                required=bool(spec.get("required", False)),
                choices=list(spec.get("choices", []) or []),
            )
        else:
            params[name] = CommandParamSpec(default=spec)

    metadata = {k: v for k, v in data.items() if k not in {"id", "name", "command", "description", "desc", "category", "params"}}
    command_id = str(data.get("id") or (Path(source_path).stem if source_path else "command"))
    return CommandDefinition(
        id=command_id,
        name=str(data.get("name") or command_id),
        command=str(data.get("command") or ""),
        params=params,
        description=str(data.get("description") or data.get("desc") or ""),
        category=str(data.get("category") or "general"),
        doc=doc,
        source_path=source_path,
        metadata=metadata,
    )


def parse_markdown_command(text: str, source_path: str | None = None) -> CommandDefinition:
    return _parse_command_markdown(text, source_path)


def parse_yaml_command(text: str, source_path: str | None = None, doc: str = "") -> CommandDefinition:
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise ValueError("YAML command definition must be a mapping")
    return command_from_mapping(data, source_path=source_path, doc=doc)


def load_command_catalog(commands_dir: str | Path | None = None) -> list[CommandDefinition]:
    base = Path(commands_dir) if commands_dir else Path(__file__).resolve().parents[1] / "commands"
    if not base.exists():
        return []

    catalog: list[CommandDefinition] = []
    for path in sorted(base.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        catalog.append(_parse_command_markdown(text, str(path)))
    return catalog


def catalog_to_index(catalog: list[CommandDefinition]) -> dict[str, CommandDefinition]:
    return {item.id: item for item in catalog}


def search_catalog(catalog: list[CommandDefinition], query: str | None = None, device_type: str | None = None) -> list[dict[str, Any]]:
    query_tokens = {token for token in re.split(r"\W+", (query or "").lower()) if token}
    results: list[tuple[int, CommandDefinition]] = []

    for item in catalog:
        haystack = " ".join(
            [
                item.id,
                item.name,
                item.command,
                item.description,
                item.category,
                item.doc,
                " ".join(str(v) for v in item.metadata.values()),
            ]
        ).lower()
        score = 0
        for token in query_tokens:
            if token in haystack:
                score += 1
        if device_type and device_type.lower() not in haystack:
            score = max(score - 1, 0)
        if query_tokens and score == 0:
            continue
        results.append((score, item))

    results.sort(key=lambda row: (-row[0], row[1].name))
    return [
        {
            "score": score,
            "command": model_to_dict(command),
        }
        for score, command in results
    ]
