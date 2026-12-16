"""Read Node package entrypoint metadata as data, without running scripts."""

from __future__ import annotations

import json


def _export_entries(value: object, key: str = ".", conditions: tuple[str, ...] = ()) -> list[dict[str, str]]:
    if isinstance(value, str):
        if value.startswith("./") and "*" not in value:
            entry = {"field": "exports", "key": key, "path": value}
            if conditions:
                entry["condition"] = ".".join(conditions)
            return [entry]
        return []
    if not isinstance(value, dict):
        return []
    entries: list[dict[str, str]] = []
    for part, target in value.items():
        if not isinstance(part, str):
            continue
        if part.startswith("."):
            entries.extend(_export_entries(target, part, conditions))
        else:
            entries.extend(_export_entries(target, key, (*conditions, part)))
    return entries


def crawl_node_package(relative_path: str, source: bytes | str) -> dict[str, object]:
    """Return literal package name, module type and declared local entrypoints."""
    try:
        data = json.loads(source)
    except (UnicodeError, ValueError, TypeError):
        return {"name": None, "moduleType": None, "entrypoints": [], "warnings": [f"{relative_path}: invalid package.json"]}
    if not isinstance(data, dict):
        return {"name": None, "moduleType": None, "entrypoints": [], "warnings": [f"{relative_path}: package.json must be an object"]}

    entrypoints: list[dict[str, str]] = []
    for field in ("main", "module"):
        path = data.get(field)
        if isinstance(path, str) and path and not path.startswith(("http:", "https:")) and "*" not in path:
            entrypoints.append({"field": field, "path": path})
    entrypoints.extend(_export_entries(data.get("exports")))
    binary = data.get("bin")
    if isinstance(binary, str) and binary and "*" not in binary:
        entrypoints.append({"field": "bin", "path": binary})
    elif isinstance(binary, dict):
        for name, path in binary.items():
            if isinstance(name, str) and isinstance(path, str) and path and "*" not in path:
                entrypoints.append({"field": "bin", "name": name, "path": path})

    module_type = data.get("type")
    return {
        "name": data.get("name") if isinstance(data.get("name"), str) else None,
        "moduleType": module_type if module_type in {"module", "commonjs"} else None,
        "entrypoints": entrypoints,
        "warnings": [],
    }
