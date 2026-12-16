"""Connect React component composition and React Router routes."""

from __future__ import annotations

from ...project_map import ProjectMap
from ..project_map import resolve_javascript_module
from ..typescript.tsconfig_crawler import TSConfig


def add_react_to_map(
    project_map: ProjectMap, files: list[dict[str, object]], configs: list[TSConfig],
) -> int:
    """Add only component links with one local or imported declaration."""
    known = {
        path for file in files
        if file.get("language") in {"JavaScript", "TypeScript"}
        if isinstance(path := file.get("path"), str)
    }
    declarations: dict[tuple[str, str], list[tuple[str, dict[str, object]]]] = {}
    for file in files:
        path, react = file.get("path"), file.get("react")
        if not isinstance(path, str) or not isinstance(react, dict):
            continue
        for component in react.get("components", []):
            name, line = component.get("name"), component.get("line")
            if not isinstance(name, str) or not isinstance(line, int):
                continue
            component_id = f"component:{path}:{line}:{name}"
            project_map.add_node(
                component_id, "component", name, path,
                line=line, language=file["language"],
            )
            project_map.add_edge(f"file:{path}", component_id, "contains")
            declarations.setdefault((path, name), []).append((component_id, component))

    def unique(path: str, name: str) -> tuple[str, dict[str, object]] | None:
        matches = declarations.get((path, name), [])
        return matches[0] if len(matches) == 1 else None

    direct_exports: dict[tuple[str, str], set[str]] = {}
    for file in files:
        path, react = file.get("path"), file.get("react")
        if not isinstance(path, str) or not isinstance(react, dict):
            continue
        for item in react.get("exports", []):
            exported, name = item.get("name"), item.get("component")
            if not isinstance(exported, str) or not isinstance(name, str):
                continue
            declaration = unique(path, name)
            if declaration is not None:
                direct_exports.setdefault((path, exported), set()).add(declaration[0])

    reexports: dict[tuple[str, str], list[tuple[str, str]]] = {}
    star_reexports: dict[str, set[str]] = {}
    for file in files:
        path = file.get("path")
        if not isinstance(path, str) or path not in known:
            continue
        for fact in file.get("imports", []):
            specifier = fact.get("specifier")
            if fact.get("kind") != "export-from" or not isinstance(specifier, str):
                continue
            target = resolve_javascript_module(path, specifier, known, configs)
            if target is None:
                continue
            for binding in fact.get("bindings", []):
                exported, original = binding.get("local"), binding.get("imported")
                if binding.get("typeOnly") or not isinstance(exported, str) or not isinstance(original, str):
                    continue
                if exported == original == "*":
                    star_reexports.setdefault(path, set()).add(target)
                else:
                    reexports.setdefault((path, exported), []).append((target, original))

    def exported_components(
        path: str, name: str, seen: frozenset[tuple[str, str]] = frozenset(),
    ) -> set[str]:
        key = (path, name)
        if key in seen or len(seen) >= 64:
            return set()
        seen = seen | {key}
        direct = direct_exports.get(key, set())
        named: set[str] = set()
        for target, original in reexports.get(key, []):
            named.update(exported_components(target, original, seen))
        if direct or named:
            return direct | named
        if name == "default":
            return set()
        stars: set[str] = set()
        for target in star_reexports.get(path, set()):
            stars.update(exported_components(target, name, seen))
        return stars

    imported: dict[tuple[str, str], set[str]] = {}
    for file in files:
        path = file.get("path")
        if not isinstance(path, str) or path not in known:
            continue
        for fact in file.get("imports", []):
            specifier = fact.get("specifier")
            if fact.get("kind") != "import" or not isinstance(specifier, str):
                continue
            target = resolve_javascript_module(path, specifier, known, configs)
            if target is None:
                continue
            for binding in fact.get("bindings", []):
                local, name = binding.get("local"), binding.get("imported")
                if binding.get("typeOnly") or not isinstance(local, str) or not isinstance(name, str):
                    continue
                imported.setdefault((path, local), set()).update(exported_components(target, name))

    by_id = {item[0]: item[1] for matches in declarations.values() for item in matches}

    def resolve(path: str, name: str) -> str | None:
        if (path, name) in declarations:
            local = unique(path, name)
            return local[0] if local is not None else None
        targets = imported.get((path, name), set())
        return next(iter(targets)) if len(targets) == 1 else None

    for (path, name), matches in declarations.items():
        for component_id, component in matches:
            for used in component.get("uses", []):
                if not isinstance(used, str):
                    continue
                target_id = resolve(path, used)
                if target_id is not None and target_id != component_id:
                    project_map.add_edge(component_id, target_id, "renders")

    resolved_views = 0
    for file in files:
        path = file.get("path")
        if not isinstance(path, str):
            continue
        for index, route in enumerate(file.get("routes", [])):
            if route.get("framework") != "React Router":
                continue
            route_id = f"route:react:{path}:{index}"
            project_map.add_node(
                route_id, "route", f"React Router {route['path']}", path,
                line=route["line"], language=file["language"],
            )
            project_map.add_edge(f"file:{path}", route_id, "contains")
            handler = route.get("handler")
            if not isinstance(handler, str):
                continue
            target_id = resolve(path, handler)
            if target_id is None:
                continue
            project_map.add_edge(route_id, target_id, "handles")
            component = by_id[target_id]
            route["view"] = {
                "path": component["path"], "name": component["name"],
                "line": component["line"], "kind": "component",
            }
            resolved_views += 1
    return resolved_views
