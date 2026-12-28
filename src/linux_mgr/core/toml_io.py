from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any


def load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        inner = ", ".join(_format_scalar(item) for item in value)
        return f"[{inner}]"
    raise TypeError(f"Unsupported TOML scalar type: {type(value).__name__}")


def _is_table_list(value: Any) -> bool:
    return isinstance(value, list) and len(value) > 0 and all(isinstance(item, dict) for item in value)


def _emit_table(lines: list[str], data: dict[str, Any], prefix: str = "") -> None:
    scalars: list[tuple[str, Any]] = []
    subtables: list[tuple[str, dict[str, Any]]] = []
    table_lists: list[tuple[str, list[dict[str, Any]]]] = []

    for key, value in data.items():
        if value is None:
            continue
        if isinstance(value, dict):
            subtables.append((key, value))
        elif _is_table_list(value):
            table_lists.append((key, value))
        else:
            scalars.append((key, value))

    for key, value in scalars:
        lines.append(f"{key} = {_format_scalar(value)}")

    for key, subtable in subtables:
        section = f"{prefix}.{key}" if prefix else key
        if lines and lines[-1] != "":
            lines.append("")
        lines.append(f"[{section}]")
        _emit_table(lines, subtable, section)

    for key, items in table_lists:
        section = f"{prefix}.{key}" if prefix else key
        for item in items:
            if lines and lines[-1] != "":
                lines.append("")
            lines.append(f"[[{section}]]")
            _emit_table(lines, item, section)


def dumps_toml(data: dict[str, Any]) -> str:
    lines: list[str] = []
    _emit_table(lines, data)
    return "\n".join(lines).rstrip() + "\n"


def dump_toml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = dumps_toml(data)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8")
    tmp_path.replace(path)
