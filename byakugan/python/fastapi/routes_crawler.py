"""Find literal FastAPI path operations without importing project code."""

from __future__ import annotations

import ast
from collections import Counter


_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}
_FACTORIES = {"FastAPI": "app", "APIRouter": "router"}


def _bound_names(statement: ast.stmt) -> list[str]:
    """Find top-level bindings so overwritten imports and owners stay unlinked."""
    if isinstance(statement, (ast.Import, ast.ImportFrom)):
        return [
            alias.asname or (
                alias.name.split(".")[0] if isinstance(statement, ast.Import) else alias.name
            )
            for alias in statement.names
            if alias.name != "*"
        ]
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [statement.name]
    return [
        node.id
        for node in ast.walk(statement)
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
    ]


def _factory_imports(
    tree: ast.Module, counts: Counter[str]
) -> tuple[dict[str, tuple[str, int]], dict[str, int]]:
    direct: dict[str, tuple[str, int]] = {}
    modules: dict[str, int] = {}
    for position, statement in enumerate(tree.body):
        if isinstance(statement, ast.ImportFrom) and statement.level == 0 and statement.module == "fastapi":
            for alias in statement.names:
                if alias.name in _FACTORIES:
                    local = alias.asname or alias.name
                    if counts[local] == 1:
                        direct[local] = (_FACTORIES[alias.name], position)
        elif isinstance(statement, ast.Import):
            for alias in statement.names:
                if alias.name == "fastapi":
                    local = alias.asname or "fastapi"
                    if counts[local] == 1:
                        modules[local] = position
    return direct, modules


def _factory_kind(
    call: ast.expr,
    direct: dict[str, tuple[str, int]],
    modules: dict[str, int],
    position: int,
) -> str | None:
    if not isinstance(call, ast.Call):
        return None
    function = call.func
    if isinstance(function, ast.Name):
        binding = direct.get(function.id)
        return binding[0] if binding and binding[1] < position else None
    if (
        isinstance(function, ast.Attribute)
        and isinstance(function.value, ast.Name)
        and modules.get(function.value.id, position) < position
    ):
        return _FACTORIES.get(function.attr)
    return None


def _owners(
    tree: ast.Module,
    counts: Counter[str],
    direct: dict[str, tuple[str, int]],
    modules: dict[str, int],
) -> dict[str, tuple[str, int]]:
    owners: dict[str, tuple[str, int]] = {}
    for position, statement in enumerate(tree.body):
        if isinstance(statement, ast.Assign):
            targets = statement.targets
            value = statement.value
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
            value = statement.value
        else:
            continue
        kind = _factory_kind(value, direct, modules, position) if value is not None else None
        if kind is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and counts[target.id] == 1:
                owners[target.id] = (kind, statement.lineno)
    return owners


def _literal_path(call: ast.Call) -> str | None:
    if len(call.args) > 1 or any(keyword.arg is None for keyword in call.keywords):
        return None
    named_paths = [keyword.value for keyword in call.keywords if keyword.arg == "path"]
    if len(named_paths) > 1 or (call.args and named_paths):
        return None
    path = call.args[0] if call.args else (named_paths[0] if named_paths else None)
    return path.value if isinstance(path, ast.Constant) and isinstance(path.value, str) else None


def _methods(call: ast.Call, decorator_name: str) -> list[str]:
    if decorator_name in _HTTP_METHODS:
        return [decorator_name.upper()]
    if decorator_name != "api_route":
        return []
    methods = next((keyword.value for keyword in call.keywords if keyword.arg == "methods"), None)
    if not isinstance(methods, (ast.List, ast.Tuple, ast.Set)) or not methods.elts:
        return []
    values: list[str] = []
    for item in methods.elts:
        if not isinstance(item, ast.Constant) or not isinstance(item.value, str):
            return []
        method = item.value.upper()
        if method.lower() not in _HTTP_METHODS:
            return []
        values.append(method)
    return sorted(set(values))


def extract_fastapi_routes(relative_path: str, source: bytes) -> dict[str, list]:
    """Return recognized FastAPI routes and parse warnings from one source file.

    Router route paths remain local to the router. Inclusion prefixes are
    resolved by a later project-level pass.
    """
    try:
        tree = ast.parse(source, filename=relative_path)
    except (SyntaxError, ValueError) as error:
        line = getattr(error, "lineno", None)
        location = f"{relative_path}:{line}" if line else relative_path
        return {
            "routes": [],
            "warnings": [
                f"Cannot parse {location}: {getattr(error, 'msg', str(error))}"
            ],
        }

    counts: Counter[str] = Counter(
        name for statement in tree.body for name in _bound_names(statement)
    )
    direct, modules = _factory_imports(tree, counts)
    owners = _owners(tree, counts, direct, modules)
    routes: list[dict[str, object]] = []
    for declaration in tree.body:
        if not isinstance(declaration, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in declaration.decorator_list:
            if (
                not isinstance(decorator, ast.Call)
                or not isinstance(decorator.func, ast.Attribute)
                or not isinstance(decorator.func.value, ast.Name)
            ):
                continue
            owner_name = decorator.func.value.id
            owner = owners.get(owner_name)
            if owner is None or owner[1] >= decorator.lineno:
                continue
            path = _literal_path(decorator)
            if path is None:
                continue
            for method in _methods(decorator, decorator.func.attr):
                routes.append({
                    "path": path,
                    "method": method,
                    "handler": declaration.name,
                    "line": decorator.lineno,
                    "kind": "route",
                    "framework": "FastAPI",
                    "owner": owner_name,
                    "ownerKind": owner[0],
                    "view": {
                        "path": relative_path,
                        "name": declaration.name,
                        "line": declaration.lineno,
                        "kind": "function",
                    },
                })
    routes.sort(key=lambda route: (route["line"], route["method"], route["path"], route["handler"]))
    return {"routes": routes, "warnings": []}
