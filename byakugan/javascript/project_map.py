"""Add resolved JavaScript and TypeScript module links to the project map."""

from __future__ import annotations

from ..project_map import ProjectMap
from .shared.module_resolver import resolve_local_module
from .typescript.tsconfig_crawler import TSConfig, resolve_tsconfig_alias


_TYPESCRIPT_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts")


def resolve_javascript_module(
    importer: str, specifier: str, known: set[str], configs: list[TSConfig],
) -> str | None:
    target = resolve_local_module(importer, specifier, known)
    if target is None and importer.endswith(_TYPESCRIPT_EXTENSIONS):
        target = resolve_tsconfig_alias(importer, specifier, known, configs)
    return target


def add_javascript_imports_to_map(
    project_map: ProjectMap,
    files: list[dict[str, object]],
    configs: list[TSConfig],
) -> int:
    """Link only imports with one scanned local source target."""
    known = {
        path for file in files
        if file.get("language") in {"JavaScript", "TypeScript"}
        if isinstance(path := file.get("path"), str)
    }
    edges: set[tuple[str, str, str, str | None]] = set()
    for file in files:
        path, imports = file.get("path"), file.get("imports")
        if not isinstance(path, str) or not isinstance(imports, list):
            continue
        for fact in imports:
            if not isinstance(fact, dict):
                continue
            specifier = fact.get("specifier")
            if not isinstance(specifier, str):
                continue
            target = resolve_javascript_module(path, specifier, known, configs)
            if target is None:
                continue
            kind = "reexports" if fact.get("kind") == "export-from" else "imports"
            via = "type" if fact.get("typeOnly") is True else None
            source_id, target_id = f"file:{path}", f"file:{target}"
            project_map.add_edge(source_id, target_id, kind, via=via)
            edges.add((source_id, target_id, kind, via))
    return len(edges)
