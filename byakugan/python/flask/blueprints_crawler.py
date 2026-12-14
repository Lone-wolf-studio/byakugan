"""Map Flask applications, Blueprints, and their proven registrations."""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from ...project_map import ProjectMap
from .routes_crawler import (
    _CONSTRUCTORS,
    _bound_names,
    _constructor_kind,
    _dotted_name,
    _local_bindings,
    _parameters,
)


@dataclass(frozen=True)
class _Owner:
    node_id: str
    path: str
    name: str
    kind: str
    line: int
    default_prefix: str | None


@dataclass(frozen=True)
class _Registration:
    source_id: str
    target_id: str | None
    target_declaration: tuple[str, str] | None
    prefix_override: bool
    prefix: str | None


def _module_file(importer: str, module: str, level: int, known: set[str]) -> str | None:
    """Resolve only a unique scanned Python module, without importing it."""
    parts = [part for part in module.split(".") if part]
    if level:
        package = list(PurePosixPath(importer).parent.parts)
        ascents = level - 1
        if ascents > len(package):
            return None
        parts = package[:len(package) - ascents] + parts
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


def _literal_prefix(call: ast.Call) -> str | None:
    if any(keyword.arg is None for keyword in call.keywords):
        return None
    values = [keyword.value for keyword in call.keywords if keyword.arg == "url_prefix"]
    if len(values) != 1:
        return None
    value = values[0]
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


def _registration_prefix(call: ast.Call) -> tuple[bool, str | None]:
    """A dynamic option suppresses the Blueprint constructor's default prefix."""
    values = [keyword.value for keyword in call.keywords if keyword.arg == "url_prefix"]
    if len(values) > 1 or any(keyword.arg is None for keyword in call.keywords):
        return True, None
    if not values:
        return False, None
    value = values[0]
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return True, value.value
    return True, None


def _blueprint_argument(call: ast.Call) -> ast.expr | None:
    if any(keyword.arg is None for keyword in call.keywords):
        return None
    values = [keyword.value for keyword in call.keywords if keyword.arg == "blueprint"]
    if len(call.args) == 1:
        return call.args[0] if not values else None
    if call.args:
        return None
    return values[0] if len(values) == 1 else None


def _collect(
    path: str,
    tree: ast.Module,
    known_paths: set[str],
    owners: dict[str, _Owner],
    route_owners: dict[tuple[str, int, str], set[str]],
    registrations: list[_Registration],
) -> dict[tuple[str, str], _Owner]:
    def scan(
        body: list[ast.stmt],
        constructors: dict[str, str],
        flask_modules: set[str],
        instances: dict[str, _Owner],
        modules: dict[str, str],
        objects: dict[str, tuple[str, str]],
    ) -> dict[str, _Owner]:
        constructors = constructors.copy()
        flask_modules = flask_modules.copy()
        instances = instances.copy()
        modules = modules.copy()
        objects = objects.copy()

        def forget(name: str) -> None:
            constructors.pop(name, None)
            flask_modules.discard(name)
            instances.pop(name, None)
            modules.pop(name, None)
            objects.pop(name, None)

        for statement in body:
            if isinstance(statement, ast.Import):
                for alias in statement.names:
                    local = alias.asname or alias.name.split(".")[0]
                    forget(local)
                    if alias.name == "flask":
                        flask_modules.add(local)
                    else:
                        target = _module_file(path, alias.name, 0, known_paths)
                        if target is not None:
                            modules[alias.asname or alias.name] = target
            elif isinstance(statement, ast.ImportFrom):
                for alias in statement.names:
                    if alias.name == "*":
                        continue
                    local = alias.asname or alias.name
                    forget(local)
                    if statement.level == 0 and statement.module == "flask":
                        kind = _CONSTRUCTORS.get(alias.name)
                        if kind is not None:
                            constructors[local] = kind
                        continue
                    parent = statement.module or ""
                    imported = f"{parent}.{alias.name}" if parent else alias.name
                    module_target = _module_file(path, imported, statement.level, known_paths)
                    if module_target is not None:
                        modules[local] = module_target
                    elif parent:
                        parent_target = _module_file(path, parent, statement.level, known_paths)
                        if parent_target is not None:
                            objects[local] = (parent_target, alias.name)
            elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
                if isinstance(statement, ast.Assign):
                    value = statement.value
                    targets = statement.targets
                else:
                    value = statement.value
                    targets = [statement.target]
                kind = _constructor_kind(value, constructors, flask_modules) if value else None
                names = set().union(*(_bound_names(target) for target in targets))
                for name in names:
                    forget(name)
                if kind and len(targets) == 1 and isinstance(targets[0], ast.Name):
                    name = targets[0].id
                    owner_id = f"flask:{kind}:{path}:{statement.lineno}:{name}"
                    owner = _Owner(
                        owner_id, path, name, kind, statement.lineno,
                        _literal_prefix(value) if kind == "blueprint" and isinstance(value, ast.Call) else None,
                    )
                    owners[owner_id] = owner
                    instances[name] = owner
            elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
                call = statement.value
                if not isinstance(call.func, ast.Attribute) or call.func.attr != "register_blueprint":
                    continue
                source_name = _dotted_name(call.func.value)
                source = instances.get(source_name) if source_name else None
                target_expr = _blueprint_argument(call)
                target_name = _dotted_name(target_expr) if target_expr else None
                if source is None or target_name is None:
                    continue
                target_id: str | None = None
                target_declaration: tuple[str, str] | None = None
                local_target = instances.get(target_name)
                if local_target is not None and local_target.kind == "blueprint":
                    target_id = local_target.node_id
                elif target_name in objects:
                    target_declaration = objects[target_name]
                else:
                    prefix, separator, name = target_name.rpartition(".")
                    if separator and prefix in modules:
                        target_declaration = (modules[prefix], name)
                if target_id is None and target_declaration is None:
                    continue
                has_override, prefix = _registration_prefix(call)
                registrations.append(_Registration(
                    source.node_id, target_id, target_declaration, has_override, prefix,
                ))
            elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for decorator in statement.decorator_list:
                    if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                        continue
                    owner_name = _dotted_name(decorator.func.value)
                    owner = instances.get(owner_name) if owner_name else None
                    if owner is not None:
                        route_owners.setdefault(
                            (path, decorator.lineno, owner_name), set()
                        ).add(owner.node_id)
                blocked = _parameters(statement) | _local_bindings(statement.body) | {statement.name}
                nested_constructors = {key: value for key, value in constructors.items() if key not in blocked}
                nested_flask_modules = flask_modules - blocked
                nested_instances = {key: value for key, value in instances.items() if key not in blocked}
                nested_modules = {key: value for key, value in modules.items() if key not in blocked}
                nested_objects = {key: value for key, value in objects.items() if key not in blocked}
                scan(
                    statement.body, nested_constructors, nested_flask_modules,
                    nested_instances, nested_modules, nested_objects,
                )
                forget(statement.name)
            elif isinstance(statement, ast.ClassDef):
                forget(statement.name)
            else:
                for name in _local_bindings([statement]):
                    forget(name)
        return instances

    module_instances = scan(tree.body, {}, set(), {}, {}, {})
    return {
        (path, name): owner
        for name, owner in module_instances.items()
        if owner.kind == "blueprint"
    }


def add_flask_blueprint_connections(
    project_map: ProjectMap,
    files: list[dict[str, object]],
    sources: Mapping[str, bytes],
) -> int:
    """Add Flask ownership and mount edges without synthesizing effective URLs."""
    known_paths = set(sources)
    owners: dict[str, _Owner] = {}
    route_owners: dict[tuple[str, int, str], set[str]] = {}
    registrations: list[_Registration] = []
    exported_blueprints: dict[tuple[str, str], _Owner] = {}
    for path in sorted(known_paths):
        try:
            tree = ast.parse(sources[path], filename=path)
        except (KeyError, OSError, SyntaxError, ValueError):
            continue
        exported_blueprints.update(
            _collect(path, tree, known_paths, owners, route_owners, registrations)
        )

    for owner in owners.values():
        label = f"Flask {'Blueprint' if owner.kind == 'blueprint' else 'app'} {owner.name}"
        project_map.add_node(
            owner.node_id, owner.kind, label, owner.path,
            line=owner.line, language="Python",
        )
        project_map.add_edge(f"file:{owner.path}", owner.node_id, "contains")

    semantic_edges: set[tuple[str, str, str, str | None]] = set()
    for file in files:
        path, routes = file.get("path"), file.get("routes")
        if not isinstance(path, str) or not isinstance(routes, list):
            continue
        for index, route in enumerate(routes):
            if not isinstance(route, dict) or route.get("framework") != "Flask":
                continue
            owner_name, line = route.get("owner"), route.get("line")
            if not isinstance(owner_name, str) or not isinstance(line, int):
                continue
            candidates = route_owners.get((path, line, owner_name), set())
            if len(candidates) != 1:
                continue
            source_id = next(iter(candidates))
            target_id = f"route:flask:{path}:{index}"
            project_map.add_edge(source_id, target_id, "declares")
            semantic_edges.add((source_id, target_id, "declares", None))

    for registration in registrations:
        target_id = registration.target_id
        if target_id is None and registration.target_declaration is not None:
            exported = exported_blueprints.get(registration.target_declaration)
            if exported is not None:
                target_id = exported.node_id
        if target_id is None:
            continue
        target = owners[target_id]
        prefix = (
            registration.prefix if registration.prefix_override else target.default_prefix
        )
        via = f"prefix={prefix}" if prefix is not None else None
        project_map.add_edge(registration.source_id, target_id, "mounts", via=via)
        semantic_edges.add((registration.source_id, target_id, "mounts", via))
    return len(semantic_edges)
