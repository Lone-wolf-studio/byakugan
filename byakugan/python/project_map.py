"""Add Python web routes and their handlers to the shared project map."""

from __future__ import annotations

from ..project_map import ProjectMap


_FRAMEWORK_IDS = {"Flask": "flask", "FastAPI": "fastapi"}


def add_python_web_routes_to_map(
    project_map: ProjectMap, files: list[dict[str, object]]
) -> None:
    """Link only routes with a recognized framework and source handler."""
    known_paths = {
        path for file in files if isinstance(path := file.get("path"), str)
    }
    for file in files:
        path, routes = file.get("path"), file.get("routes")
        if not isinstance(path, str) or not isinstance(routes, list):
            continue
        for index, route in enumerate(routes):
            if not isinstance(route, dict):
                continue
            framework = route.get("framework")
            framework_id = _FRAMEWORK_IDS.get(framework) if isinstance(framework, str) else None
            route_path, method, line = route.get("path"), route.get("method"), route.get("line")
            if (
                framework_id is None
                or not isinstance(route_path, str)
                or not isinstance(method, str)
                or not isinstance(line, int)
            ):
                continue

            route_id = f"route:{framework_id}:{path}:{index}"
            project_map.add_node(
                route_id, "route", f"{framework} {method} {route_path}", path,
                line=line, language="Python",
            )
            project_map.add_edge(f"file:{path}", route_id, "contains")

            view = route.get("view")
            if not isinstance(view, dict):
                continue
            view_path, name, view_line = view.get("path"), view.get("name"), view.get("line")
            if (
                not isinstance(view_path, str)
                or view_path not in known_paths
                or not isinstance(name, str)
                or not isinstance(view_line, int)
            ):
                continue
            view_id = f"view:{view_path}:{view_line}:{name}"
            project_map.add_node(
                view_id, "view", name, view_path,
                line=view_line, language="Python",
            )
            project_map.add_edge(f"file:{view_path}", view_id, "contains")
            project_map.add_edge(route_id, view_id, "handles")
