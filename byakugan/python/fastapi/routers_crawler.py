"""Connect FastAPI applications, routers, and their declared path operations."""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Mapping
from pathlib import PurePosixPath

from ...project_map import ProjectMap


def _dotted_name(expression: ast.expr) -> str | None:
    if isinstance(expression, ast.Name):
        return expression.id
    if isinstance(expression, ast.Attribute):
        parent = _dotted_name(expression.value)
        return f"{parent}.{expression.attr}" if parent else None
    return None


def _module_file(importer: str, module: str, level: int, known: set[str]) -> str | None:
    parts = [part for part in module.split(".") if part]
    if level:
        package = list(PurePosixPath(importer).parent.parts)
        ascents = level - 1
        if ascents > len(package):
            return None
        parts = package[: len(package) - ascents] + parts
    if not parts:
        return None
    stem = "/".join(parts)
    candidates = (f"{stem}.py", f"{stem}/__init__.py")
    exact = [candidate for candidate in candidates if candidate in known]
    if len(exact) == 1:
        return exact[0]
    if exact or level:
        return None
    matches = {
        path for path in known
        if any(path.endswith(f"/{candidate}") for candidate in candidates)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def _bindings(
    tree: ast.Module,
    importer: str,
    known: set[str],
) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """Resolve imported modules and names to unique scanned Python files."""
    modules: dict[str, str] = {}
    objects: dict[str, tuple[str, str]] = {}
    for statement in tree.body:
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                target = _module_file(importer, alias.name, 0, known)
                if target:
                    modules[alias.asname or alias.name] = target
        elif isinstance(statement, ast.ImportFrom):
            for alias in statement.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                prefix = statement.module or ""
                module_name = f"{prefix}.{alias.name}" if prefix else alias.name
                target = _module_file(importer, module_name, statement.level, known)
                if target:
                    modules[local] = target
                elif prefix:
                    parent = _module_file(importer, prefix, statement.level, known)
                    if parent:
                        objects[local] = parent, alias.name
    return modules, objects


def _bound_names(statement: ast.stmt) -> list[str]:
    if isinstance(statement, (ast.Import, ast.ImportFrom)):
        return [
            alias.asname or (
                alias.name.split(".")[0] if isinstance(statement, ast.Import) else alias.name
            )
            for alias in statement.names if alias.name != "*"
        ]
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [statement.name]
    return [
        node.id for node in ast.walk(statement)
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
    ]


def _owners(tree: ast.Module, counts: Counter[str]) -> dict[str, tuple[str, int]]:
    """Resolve only uniquely bound FastAPI and APIRouter instances."""
    direct: dict[str, tuple[str, int]] = {}
    modules: dict[str, int] = {}
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom) and statement.level == 0 and statement.module == "fastapi":
            for alias in statement.names:
                kind = {"FastAPI": "app", "APIRouter": "router"}.get(alias.name)
                local = alias.asname or alias.name
                if kind and counts[local] == 1:
                    direct[local] = kind, statement.lineno
        elif isinstance(statement, ast.Import):
            for alias in statement.names:
                if alias.name == "fastapi":
                    local = alias.asname or "fastapi"
                    if counts[local] == 1:
                        modules[local] = statement.lineno

    owners: dict[str, tuple[str, int]] = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets, value = statement.targets, statement.value
        elif isinstance(statement, ast.AnnAssign):
            targets, value = [statement.target], statement.value
        else:
            continue
        if not isinstance(value, ast.Call):
            continue
        function = value.func
        kind = None
        if isinstance(function, ast.Name) and function.id in direct:
            candidate, import_line = direct[function.id]
            if import_line < statement.lineno:
                kind = candidate
        elif (
            isinstance(function, ast.Attribute)
            and isinstance(function.value, ast.Name)
            and function.value.id in modules
            and modules[function.value.id] < statement.lineno
        ):
            kind = {"FastAPI": "app", "APIRouter": "router"}.get(function.attr)
        if kind is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and counts[target.id] == 1:
                owners[target.id] = kind, statement.lineno
    return owners


def _owner_id(path: str, name: str, kind: str, line: int) -> str:
    return f"fastapi:{kind}:{path}:{line}:{name}"


def _router_argument(call: ast.Call) -> ast.expr | None:
    if any(isinstance(argument, ast.Starred) for argument in call.args):
        return None
    if any(keyword.arg is None for keyword in call.keywords):
        return None
    named = [keyword.value for keyword in call.keywords if keyword.arg == "router"]
    if len(call.args) == 1 and not named:
        return call.args[0]
    if not call.args and len(named) == 1:
        return named[0]
    return None


def _prefix_label(call: ast.Call) -> tuple[bool, str | None]:
    """Return whether the registration prefix is static and its edge label."""
    if any(keyword.arg is None for keyword in call.keywords):
        return False, None
    prefixes = [keyword.value for keyword in call.keywords if keyword.arg == "prefix"]
    if not prefixes:
        return True, None
    if len(prefixes) != 1:
        return False, None
    prefix = prefixes[0]
    if isinstance(prefix, ast.Constant) and isinstance(prefix.value, str):
        return True, f"prefix={prefix.value}"
    return False, None


def _import_lines(tree: ast.Module) -> dict[str, int]:
    lines: dict[str, int] = {}
    for statement in tree.body:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            for name in _bound_names(statement):
                lines[name] = statement.lineno
    return lines


def _target_router(
    expression: ast.expr,
    importer: str,
    owner_ids: dict[tuple[str, str], tuple[str, str, int]],
    modules: dict[str, str],
    objects: dict[str, tuple[str, str]],
    counts: Counter[str],
    import_lines: dict[str, int],
    call_line: int,
) -> tuple[str, str] | None:
    if isinstance(expression, ast.Name):
        name = expression.id
        if (importer, name) in owner_ids:
            return importer, name
        if counts[name] == 1 and import_lines.get(name, call_line) < call_line:
            return objects.get(name)
        return None
    dotted = _dotted_name(expression)
    if not dotted:
        return None
    module_name, separator, name = dotted.rpartition(".")
    first_name = module_name.split(".")[0]
    if (
        not separator or counts[first_name] != 1
        or import_lines.get(first_name, call_line) >= call_line
    ):
        return None
    path = modules.get(module_name)
    return (path, name) if path else None


def add_fastapi_router_connections(
    project_map: ProjectMap,
    files: list[dict[str, object]],
    sources: Mapping[str, bytes],
) -> int:
    """Add only source-backed FastAPI owner and router-registration links.

    Router route paths remain local. This pass records registration prefixes
    as edge metadata and never constructs an effective URL from imports.
    """
    before = len(project_map.as_dict()["edges"])
    known = set(sources)
    trees: dict[str, ast.Module] = {}
    owner_ids: dict[tuple[str, str], tuple[str, str, int]] = {}
    binding_counts: dict[str, Counter[str]] = {}

    for file in files:
        path = file.get("path")
        if not isinstance(path, str) or path not in known:
            continue
        try:
            tree = ast.parse(sources[path], filename=path)
        except (KeyError, OSError, SyntaxError, ValueError):
            continue
        trees[path] = tree
        counts: Counter[str] = Counter(
            name for statement in tree.body for name in _bound_names(statement)
        )
        binding_counts[path] = counts
        for name, (kind, line) in _owners(tree, counts).items():
            node_id = _owner_id(path, name, kind, line)
            project_map.add_node(
                node_id, kind, f"FastAPI {kind}: {name}", path,
                line=line, language="Python",
            )
            project_map.add_edge(f"file:{path}", node_id, "contains")
            owner_ids[(path, name)] = (node_id, kind, line)

    known_nodes = {node["id"] for node in project_map.as_dict()["nodes"]}
    for file in files:
        path = file.get("path")
        routes = file.get("routes")
        if not isinstance(path, str) or not isinstance(routes, list):
            continue
        for index, route in enumerate(routes):
            if not isinstance(route, dict) or route.get("framework") != "FastAPI":
                continue
            name = route.get("owner")
            if not isinstance(name, str):
                continue
            owner = owner_ids.get((path, name))
            route_id = f"route:fastapi:{path}:{index}"
            if owner is not None and route_id in known_nodes and route.get("ownerKind") == owner[1]:
                project_map.add_edge(owner[0], route_id, "declares")

    for path, tree in trees.items():
        modules, objects = _bindings(tree, path, known)
        counts = binding_counts[path]
        import_lines = _import_lines(tree)
        for statement in tree.body:
            if not isinstance(statement, ast.Expr):
                continue
            call = statement.value
            if (
                not isinstance(call, ast.Call)
                or not isinstance(call.func, ast.Attribute)
                or call.func.attr != "include_router"
                or not isinstance(call.func.value, ast.Name)
            ):
                continue
            source = owner_ids.get((path, call.func.value.id))
            if source is None or source[2] >= call.lineno:
                continue
            argument = _router_argument(call)
            prefix_is_static, prefix = _prefix_label(call)
            if argument is None or not prefix_is_static:
                continue
            target_ref = _target_router(
                argument, path, owner_ids, modules, objects, counts,
                import_lines, call.lineno,
            )
            if target_ref is None:
                continue
            target = owner_ids.get(target_ref)
            if target is None or target[1] != "router":
                continue
            if target_ref[0] == path and target[2] >= call.lineno:
                continue
            project_map.add_edge(source[0], target[0], "includes", via=prefix)

    return len(project_map.as_dict()["edges"]) - before
