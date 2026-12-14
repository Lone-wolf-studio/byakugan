"""Add statically discovered Django declarations to the shared project map."""

from __future__ import annotations

import ast

from ...project_map import ProjectMap
from .views_crawler import _module_file


def _models_in_file(file: dict[str, object]) -> list[dict[str, object]]:
    models = file.get("models")
    return [model for model in models if isinstance(model, dict)] if isinstance(models, list) else []


def _routes_in_file(file: dict[str, object]) -> list[dict[str, object]]:
    routes = file.get("routes")
    return [
        route for route in routes
        if isinstance(route, dict) and route.get("framework", "Django") == "Django"
    ] if isinstance(routes, list) else []


def _included_module(handler: object) -> str | None:
    """Read a literal module name from an already recognized include call."""
    if not isinstance(handler, str):
        return None
    try:
        expression = ast.parse(handler, mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(expression, ast.Call) or not expression.args:
        return None
    module = expression.args[0]
    if not isinstance(module, ast.Constant) or not isinstance(module.value, str):
        return None
    name = module.value
    return name if all(part.isidentifier() for part in name.split(".")) else None


def add_django_to_map(project_map: ProjectMap, files: list[dict[str, object]]) -> None:
    """Add Django nodes and links only where the scan has a unique source target.

    Every source file has already been added to ``project_map``. The legacy
    ``files`` findings remain the source of truth; this adapter does not read
    or execute project files.
    """
    model_ids: dict[tuple[str, str], list[str]] = {}
    view_ids: set[str] = set()
    python_paths = {
        path
        for file in files
        if file.get("language") == "Python"
        if isinstance(path := file.get("path"), str)
    }

    # Declare every target first so semantic links can refer across files.
    for file in files:
        path = file.get("path")
        if not isinstance(path, str):
            continue
        file_id = f"file:{path}"

        for model in _models_in_file(file):
            name, line = model.get("name"), model.get("line")
            if not isinstance(name, str) or not isinstance(line, int):
                continue
            model_id = f"model:{path}:{line}:{name}"
            project_map.add_node(model_id, "model", name, path, line=line, language="Python")
            project_map.add_edge(file_id, model_id, "contains")
            model_ids.setdefault((path, name), []).append(model_id)

        for index, route in enumerate(_routes_in_file(file)):
            route_path, method, line = route.get("path"), route.get("method"), route.get("line")
            if not isinstance(route_path, str) or not isinstance(method, str) or not isinstance(line, int):
                continue
            route_id = f"route:{path}:{index}"
            project_map.add_node(
                route_id, "route", f"{method} {route_path}", path,
                line=line, language="Python",
            )
            project_map.add_edge(file_id, route_id, "contains")

            view = route.get("view")
            if not isinstance(view, dict):
                continue
            view_path, view_name, view_line = view.get("path"), view.get("name"), view.get("line")
            if not isinstance(view_path, str) or not isinstance(view_name, str) or not isinstance(view_line, int):
                continue
            view_id = f"view:{view_path}:{view_line}:{view_name}"
            if view_id not in view_ids:
                project_map.add_node(
                    view_id, "view", view_name, view_path,
                    line=view_line, language="Python",
                )
                project_map.add_edge(f"file:{view_path}", view_id, "contains")
                view_ids.add(view_id)

    for file in files:
        path = file.get("path")
        if not isinstance(path, str):
            continue

        for index, route in enumerate(_routes_in_file(file)):
            if route.get("kind") == "include":
                module = _included_module(route.get("handler"))
                if module is not None:
                    target_path = _module_file(path, module, 0, python_paths)
                    if target_path is not None:
                        project_map.add_edge(
                            f"route:{path}:{index}", f"file:{target_path}", "includes"
                        )

            view = route.get("view")
            if not isinstance(view, dict):
                continue
            view_path, view_name, view_line = view.get("path"), view.get("name"), view.get("line")
            view_id = f"view:{view_path}:{view_line}:{view_name}"
            if view_id in view_ids:
                project_map.add_edge(f"route:{path}:{index}", view_id, "handles")

        for model in _models_in_file(file):
            name, line = model.get("name"), model.get("line")
            if not isinstance(name, str) or not isinstance(line, int):
                continue
            source_id = f"model:{path}:{line}:{name}"
            relationships = model.get("relationships")
            if not isinstance(relationships, list):
                continue
            for relationship in relationships:
                if not isinstance(relationship, dict):
                    continue
                target, field = relationship.get("target"), relationship.get("field")
                if not isinstance(target, str) or not isinstance(field, str):
                    continue
                if target == "self":
                    target_id = source_id
                elif target.isidentifier():
                    matches = model_ids.get((path, target), [])
                    target_id = matches[0] if len(matches) == 1 else None
                else:
                    target_id = None
                if target_id is not None:
                    project_map.add_edge(source_id, target_id, "relates_to", via=field)
