"""Connect route-linked Django views to models they reference in source."""

from __future__ import annotations

import ast
from collections.abc import Mapping

from ...project_map import ProjectMap
from .views_crawler import _bindings, _dotted_name


_Declaration = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


def _model_ids(files: list[dict[str, object]]) -> dict[tuple[str, str], str]:
    """Index only model names that identify one discovered declaration."""
    candidates: dict[tuple[str, str], list[str]] = {}
    for file in files:
        path, models = file.get("path"), file.get("models")
        if not isinstance(path, str) or not isinstance(models, list):
            continue
        for model in models:
            if not isinstance(model, dict):
                continue
            name, line = model.get("name"), model.get("line")
            if isinstance(name, str) and isinstance(line, int):
                candidates.setdefault((path, name), []).append(f"model:{path}:{line}:{name}")
    return {key: ids[0] for key, ids in candidates.items() if len(ids) == 1}


def _linked_views(files: list[dict[str, object]]) -> dict[str, set[tuple[str, int]]]:
    linked: dict[str, set[tuple[str, int]]] = {}
    for file in files:
        routes = file.get("routes")
        if not isinstance(routes, list):
            continue
        for route in routes:
            if not isinstance(route, dict) or route.get("framework", "Django") != "Django":
                continue
            view = route.get("view")
            if not isinstance(view, dict):
                continue
            path, name, line = view.get("path"), view.get("name"), view.get("line")
            if isinstance(path, str) and isinstance(name, str) and isinstance(line, int):
                linked.setdefault(path, set()).add((name, line))
    return linked


class _BoundNames(ast.NodeVisitor):
    """Names rebound in one scope; nested declarations have their own scope."""

    def __init__(self) -> None:
        self.names: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.names.add(node.name)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.names.add(node.name)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.names.add(node.name)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        pass

    def visit_Import(self, node: ast.Import) -> None:
        self.names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.names.update(alias.asname or alias.name for alias in node.names if alias.name != "*")

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        self.names.update(node.names)

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self.names.update(node.names)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self.names.add(node.name)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self.names.add(node.rest)
        self.generic_visit(node)


def _bound_in(statements: list[ast.stmt]) -> set[str]:
    visitor = _BoundNames()
    for statement in statements:
        visitor.visit(statement)
    return visitor.names


def _parameters(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    args = function.args
    names = {arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    return names


def _module_shadowing(tree: ast.Module) -> set[str]:
    """Discard import names also assigned or imported elsewhere in the module."""
    imports: dict[str, int] = {}
    for statement in tree.body:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            for alias in statement.names:
                if alias.name == "*":
                    continue
                name = alias.asname or (
                    alias.name.split(".")[0] if isinstance(statement, ast.Import) else alias.name
                )
                imports[name] = imports.get(name, 0) + 1
    other = _bound_in([
        statement for statement in tree.body
        if not isinstance(statement, (ast.Import, ast.ImportFrom))
    ])
    return other | {name for name, count in imports.items() if count > 1}


class _ModelReferences(ast.NodeVisitor):
    def __init__(
        self,
        direct: dict[str, str],
        modules: dict[str, str],
        model_ids: dict[tuple[str, str], str],
        blocked: set[str],
    ) -> None:
        self.direct = direct
        self.modules = modules
        self.model_ids = model_ids
        self.blocked = blocked
        self.found: set[str] = set()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load) and node.id not in self.blocked:
            model_id = self.direct.get(node.id)
            if model_id:
                self.found.add(model_id)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, ast.Load):
            module_name = _dotted_name(node.value)
            if module_name and module_name.split(".")[0] not in self.blocked:
                module_path = self.modules.get(module_name)
                model_id = self.model_ids.get((module_path, node.attr)) if module_path else None
                if model_id:
                    self.found.add(model_id)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        pass

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        pass

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        pass

    def visit_Lambda(self, node: ast.Lambda) -> None:
        pass


def _references(
    declaration: _Declaration,
    direct: dict[str, str],
    modules: dict[str, str],
    model_ids: dict[tuple[str, str], str],
) -> set[str]:
    found: set[str] = set()
    scopes: list[tuple[list[ast.stmt], set[str]]] = []
    if isinstance(declaration, ast.ClassDef):
        scopes.append((declaration.body, _bound_in(declaration.body)))
        for statement in declaration.body:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scopes.append((statement.body, _bound_in(statement.body) | _parameters(statement)))
    else:
        scopes.append((declaration.body, _bound_in(declaration.body) | _parameters(declaration)))

    for statements, blocked in scopes:
        visitor = _ModelReferences(direct, modules, model_ids, blocked)
        for statement in statements:
            visitor.visit(statement)
        found.update(visitor.found)
    return found


def add_django_view_model_connections(
    project_map: ProjectMap,
    files: list[dict[str, object]],
    sources: Mapping[str, bytes],
) -> int:
    """Add `uses` links for statically resolved view and model declarations."""
    model_ids = _model_ids(files)
    linked_views = _linked_views(files)
    if not model_ids or not linked_views:
        return 0

    known_paths = set(sources)
    known_nodes = {node["id"] for node in project_map.as_dict()["nodes"]}
    existing = {
        (edge["source"], edge["target"])
        for edge in project_map.as_dict()["edges"] if edge["kind"] == "uses"
    }
    added = 0

    for path, declarations in sorted(linked_views.items()):
        if path not in known_paths:
            continue
        try:
            tree = ast.parse(sources[path], filename=path)
        except (KeyError, OSError, SyntaxError, ValueError):
            continue

        module_bindings, object_bindings = _bindings(tree, path, known_paths)
        blocked_module_names = _module_shadowing(tree)
        direct = {
            local: model_ids[target]
            for local, target in object_bindings.items()
            if local not in blocked_module_names and target in model_ids
        }
        modules = {
            local: target
            for local, target in module_bindings.items()
            if local.split(".")[0] not in blocked_module_names
        }

        for name, line in sorted(declarations):
            matches = [
                node for node in tree.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and node.name == name and node.lineno == line
            ]
            if len(matches) != 1:
                continue
            view_id = f"view:{path}:{line}:{name}"
            if view_id not in known_nodes:
                continue
            for model_id in sorted(_references(matches[0], direct, modules, model_ids)):
                if model_id in known_nodes and (view_id, model_id) not in existing:
                    project_map.add_edge(view_id, model_id, "uses")
                    existing.add((view_id, model_id))
                    added += 1
    return added
