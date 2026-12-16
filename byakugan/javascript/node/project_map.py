"""Connect Node entrypoints and Express routers to scanned source files."""

from __future__ import annotations

import posixpath

from ...project_map import ProjectMap
from ..project_map import resolve_javascript_module
from ..shared.module_resolver import resolve_source_stem
from ..typescript.tsconfig_crawler import TSConfig


def add_node_packages_to_map(
    project_map: ProjectMap, packages: list[dict[str, object]],
    files: list[dict[str, object]],
) -> None:
    known = {
        path for file in files
        if file.get("language") in {"JavaScript", "TypeScript"}
        if isinstance(path := file.get("path"), str)
    }
    for package in packages:
        path = package.get("path")
        if not isinstance(path, str):
            continue
        package_id = f"package:{path}"
        name = package.get("name")
        project_map.add_node(
            package_id, "package", name if isinstance(name, str) else path,
            path, language="JavaScript",
        )
        entries = package.get("entrypoints")
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            candidate = entry.get("path")
            if not isinstance(candidate, str) or candidate.startswith(("/", "\\")) or "\\" in candidate:
                continue
            stem = posixpath.normpath(posixpath.join(posixpath.dirname(path), candidate))
            target = resolve_source_stem(stem, known)
            if target is not None:
                project_map.add_edge(
                    package_id, f"file:{target}", "entrypoint", via=entry.get("field")
                )


def add_express_to_map(
    project_map: ProjectMap, files: list[dict[str, object]], configs: list[TSConfig],
) -> int:
    """Link declarations, routes, and mounts with proven local router targets."""
    known = {
        path for file in files
        if file.get("language") in {"JavaScript", "TypeScript"}
        if isinstance(path := file.get("path"), str)
    }
    by_path = {file["path"]: file for file in files if file.get("path") in known}
    owners: dict[tuple[str, str], str] = {}
    for file in files:
        path = file.get("path")
        express = file.get("express")
        if not isinstance(path, str) or not isinstance(express, dict):
            continue
        for owner in express.get("owners", []):
            name, kind, line = owner.get("name"), owner.get("kind"), owner.get("line")
            if not isinstance(name, str) or kind not in {"app", "router"} or not isinstance(line, int):
                continue
            owner_id = f"express:{path}:{line}:{name}"
            project_map.add_node(
                owner_id, kind, name, path, line=line, language=file["language"]
            )
            project_map.add_edge(f"file:{path}", owner_id, "contains")
            owners[(path, name)] = owner_id

    resolved_views = 0
    for file in files:
        path = file.get("path")
        if not isinstance(path, str):
            continue
        for index, route in enumerate(file.get("routes", [])):
            if route.get("framework") != "Express":
                continue
            owner_id = owners.get((path, route.get("owner")))
            route_id = f"route:express:{path}:{index}"
            project_map.add_node(
                route_id, "route", f"Express {route['method']} {route['path']}", path,
                line=route["line"], language=file["language"],
            )
            project_map.add_edge(f"file:{path}", route_id, "contains")
            if owner_id is not None:
                project_map.add_edge(owner_id, route_id, "serves")
            view = route.get("view")
            if not isinstance(view, dict):
                continue
            view_path, name, line = view.get("path"), view.get("name"), view.get("line")
            if view_path != path or not isinstance(name, str) or not isinstance(line, int):
                continue
            view_id = f"view:{path}:{line}:{name}"
            project_map.add_node(view_id, "view", name, path, line=line, language=file["language"])
            project_map.add_edge(f"file:{path}", view_id, "contains")
            project_map.add_edge(route_id, view_id, "handles")
            resolved_views += 1

    for file in files:
        path, express = file.get("path"), file.get("express")
        if not isinstance(path, str) or not isinstance(express, dict):
            continue
        for mount in express.get("mounts", []):
            source_id = owners.get((path, mount.get("owner")))
            if source_id is None:
                continue
            target_id = None
            if mount.get("targetKind") == "router":
                target_id = owners.get((path, mount.get("target")))
            elif mount.get("targetKind") == "import":
                specifier, exported = mount.get("specifier"), mount.get("imported")
                if not isinstance(specifier, str) or not isinstance(exported, str):
                    continue
                target_path = resolve_javascript_module(path, specifier, known, configs)
                if target_path is None:
                    continue
                target_express = by_path[target_path].get("express", {})
                if not isinstance(target_express, dict):
                    continue
                exported = "default" if exported == "*" else exported
                targets = {
                    owner_id for item in target_express.get("exports", [])
                    if item.get("name") == exported and item.get("ownerKind") == "router"
                    if (owner_id := owners.get((target_path, item.get("owner")))) is not None
                }
                if len(targets) == 1:
                    target_id = next(iter(targets))
            if target_id is not None:
                project_map.add_edge(source_id, target_id, "mounts", via=mount.get("path"))
    return resolved_views
