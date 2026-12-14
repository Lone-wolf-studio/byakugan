"""Find Flask route declarations without importing the inspected application."""

from __future__ import annotations

import ast


_CONSTRUCTORS = {"Flask": "app", "Blueprint": "blueprint"}
_METHOD_SHORTCUTS = {
    "get": "GET",
    "post": "POST",
    "put": "PUT",
    "patch": "PATCH",
    "delete": "DELETE",
    "head": "HEAD",
    "options": "OPTIONS",
}


def _dotted_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else None
    return None


def _bound_names(node: ast.expr) -> set[str]:
    """Return simple names overwritten by an assignment target."""
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, (ast.Tuple, ast.List)):
        return set().union(*(_bound_names(element) for element in node.elts))
    return set()


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    args = node.args
    names = {arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    return names


class _LocalBindings(ast.NodeVisitor):
    """Collect names that make inherited bindings uncertain in a function."""

    def __init__(self) -> None:
        self.names: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_Import(self, node: ast.Import) -> None:
        self.names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.names.update(alias.asname or alias.name for alias in node.names if alias.name != "*")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.names.add(node.name)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.names.add(node.name)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.names.add(node.name)


def _local_bindings(body: list[ast.stmt]) -> set[str]:
    visitor = _LocalBindings()
    for statement in body:
        visitor.visit(statement)
    return visitor.names


def _constructor_kind(
    value: ast.expr,
    constructors: dict[str, str],
    flask_modules: set[str],
) -> str | None:
    if not isinstance(value, ast.Call):
        return None
    name = _dotted_name(value.func)
    if name in constructors:
        return constructors[name]
    prefix, separator, constructor = (name or "").rpartition(".")
    if separator and prefix in flask_modules:
        return _CONSTRUCTORS.get(constructor)
    return None


def _literal_path(call: ast.Call) -> str | None:
    if len(call.args) > 1:
        return None
    path = call.args[0] if call.args else None
    for keyword in call.keywords:
        if keyword.arg == "rule":
            if path is not None:
                return None
            path = keyword.value
    if isinstance(path, ast.Constant) and isinstance(path.value, str):
        return path.value
    return None


def _methods(call: ast.Call, decorator_name: str) -> list[str] | None:
    if any(keyword.arg is None for keyword in call.keywords):
        return None
    if decorator_name in _METHOD_SHORTCUTS:
        if any(keyword.arg == "methods" for keyword in call.keywords):
            return None
        return [_METHOD_SHORTCUTS[decorator_name]]
    method_values = [keyword.value for keyword in call.keywords if keyword.arg == "methods"]
    if not method_values:
        return ["GET"]
    if len(method_values) != 1 or not isinstance(method_values[0], (ast.List, ast.Tuple)):
        return None
    methods: set[str] = set()
    for item in method_values[0].elts:
        if not isinstance(item, ast.Constant) or not isinstance(item.value, str):
            return None
        method = item.value.strip().upper()
        if not method:
            return None
        methods.add(method)
    return sorted(methods) or None


def _decorated_routes(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    relative_path: str,
    instances: dict[str, str],
) -> list[dict[str, object]]:
    routes: list[dict[str, object]] = []
    for decorator in node.decorator_list:
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            continue
        owner = _dotted_name(decorator.func.value)
        if owner not in instances:
            continue
        operation = decorator.func.attr
        if operation != "route" and operation not in _METHOD_SHORTCUTS:
            continue
        route_path = _literal_path(decorator)
        methods = _methods(decorator, operation)
        if route_path is None or methods is None:
            continue
        for method in methods:
            routes.append({
                "path": route_path,
                "method": method,
                "handler": node.name,
                "line": decorator.lineno,
                "kind": "route",
                "framework": "Flask",
                "owner": owner,
                "ownerKind": instances[owner],
                "view": {
                    "path": relative_path,
                    "name": node.name,
                    "line": node.lineno,
                    "kind": "function",
                },
            })
    return routes


def _scan_body(
    body: list[ast.stmt],
    relative_path: str,
    constructors: dict[str, str],
    flask_modules: set[str],
    instances: dict[str, str],
    routes: list[dict[str, object]],
) -> None:
    """Track local bindings in source order, including Flask app factories."""
    constructors = constructors.copy()
    flask_modules = flask_modules.copy()
    instances = instances.copy()

    def forget(name: str) -> None:
        constructors.pop(name, None)
        flask_modules.discard(name)
        instances.pop(name, None)

    for statement in body:
        if isinstance(statement, ast.ImportFrom):
            for alias in statement.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                forget(local)
                if statement.level == 0 and statement.module == "flask":
                    kind = _CONSTRUCTORS.get(alias.name)
                    if kind:
                        constructors[local] = kind
        elif isinstance(statement, ast.Import):
            for alias in statement.names:
                local = alias.asname or alias.name.split(".")[0]
                forget(local)
                if alias.name == "flask":
                    flask_modules.add(local)
        elif isinstance(statement, ast.Assign):
            kind = _constructor_kind(statement.value, constructors, flask_modules)
            bound = set().union(*(_bound_names(target) for target in statement.targets))
            for name in bound:
                forget(name)
            if kind and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                instances[statement.targets[0].id] = kind
        elif isinstance(statement, ast.AnnAssign):
            kind = (
                _constructor_kind(statement.value, constructors, flask_modules)
                if statement.value is not None else None
            )
            for name in _bound_names(statement.target):
                forget(name)
            if kind and isinstance(statement.target, ast.Name):
                instances[statement.target.id] = kind
        elif isinstance(statement, ast.AugAssign):
            for name in _bound_names(statement.target):
                forget(name)
        elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            routes.extend(_decorated_routes(statement, relative_path, instances))
            nested_instances = instances.copy()
            nested_constructors = constructors.copy()
            nested_modules = flask_modules.copy()
            for name in _parameters(statement) | _local_bindings(statement.body) | {statement.name}:
                nested_instances.pop(name, None)
                nested_constructors.pop(name, None)
                nested_modules.discard(name)
            _scan_body(
                statement.body, relative_path, nested_constructors,
                nested_modules, nested_instances, routes,
            )
            forget(statement.name)
        elif isinstance(statement, ast.ClassDef):
            forget(statement.name)
        else:
            # A conditional assignment or loop target makes later use uncertain.
            for name in _local_bindings([statement]):
                forget(name)


def extract_flask_routes(relative_path: str, source: bytes) -> dict[str, list]:
    """Return literal Flask route facts with source locations and safe warnings."""
    result: dict[str, list] = {"routes": [], "warnings": []}
    try:
        tree = ast.parse(source, filename=relative_path)
    except (SyntaxError, ValueError) as error:
        line = getattr(error, "lineno", None)
        location = f"{relative_path}:{line}" if line else relative_path
        result["warnings"].append(
            f"Cannot parse {location}: {getattr(error, 'msg', str(error))}"
        )
        return result

    routes: list[dict[str, object]] = []
    _scan_body(tree.body, relative_path, {}, set(), {}, routes)
    result["routes"] = sorted(
        routes,
        key=lambda route: (
            route["line"], route["path"], route["method"], route["handler"], route["owner"],
        ),
    )
    return result
