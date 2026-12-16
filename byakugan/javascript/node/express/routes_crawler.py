"""Conservatively find Express routes without evaluating JavaScript source."""

from __future__ import annotations

from dataclasses import dataclass

from ...shared.imports_crawler import extract_imports
from ...shared.tokens import Token, tokenize


_ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "all"}
_DECLARATIONS = {"const", "let", "var"}


@dataclass(frozen=True)
class _Owner:
    name: str
    kind: str
    line: int


def _match(tokens: list[Token], start: int, opening: str, closing: str) -> int | None:
    if start >= len(tokens) or tokens[start].value != opening:
        return None
    depth = 0
    for index in range(start, len(tokens)):
        value = tokens[index].value
        if value == opening:
            depth += 1
        elif value == closing:
            depth -= 1
            if depth == 0:
                return index
    return None


def _args(tokens: list[Token], opening: int) -> tuple[list[list[Token]], int] | None:
    """Split call arguments only at commas outside nested expressions."""
    closing = _match(tokens, opening, "(", ")")
    if closing is None:
        return None
    if closing == opening + 1:
        return [], closing
    result: list[list[Token]] = []
    start = opening + 1
    stack: list[str] = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    for index in range(opening + 1, closing):
        value = tokens[index].value
        if value in pairs:
            stack.append(pairs[value])
        elif stack and value == stack[-1]:
            stack.pop()
        elif value == "," and not stack:
            result.append(tokens[start:index])
            start = index + 1
    result.append(tokens[start:closing])
    return result, closing


def _string(argument: list[Token]) -> str | None:
    return argument[0].value if len(argument) == 1 and argument[0].kind == "string" else None


def _name(argument: list[Token]) -> str | None:
    return argument[0].value if len(argument) == 1 and argument[0].kind == "identifier" else None


def _depths(tokens: list[Token]) -> list[int]:
    depths: list[int] = []
    depth = 0
    for token in tokens:
        if token.value == "}":
            depth = max(depth - 1, 0)
        depths.append(depth)
        if token.value == "{":
            depth += 1
    return depths


def _call_end(tokens: list[Token], opening: int) -> int | None:
    return _match(tokens, opening, "(", ")")


def _require_express(tokens: list[Token], start: int) -> int | None:
    """Return the close of a literal require('express') expression."""
    if start + 2 >= len(tokens) or tokens[start].value != "require" or tokens[start + 1].value != "(":
        return None
    parsed = _args(tokens, start + 1)
    if parsed is None:
        return None
    arguments, closing = parsed
    return closing if len(arguments) == 1 and _string(arguments[0]) == "express" else None


def _constructor(
    tokens: list[Token], start: int, factories: set[str], router_factories: set[str],
) -> tuple[str | None, int | None]:
    """Recognize a complete Express app or Router constructor call."""
    if start >= len(tokens):
        return None, None
    first = tokens[start].value
    if first in factories and start + 1 < len(tokens):
        if tokens[start + 1].value == "(":
            return "app", _call_end(tokens, start + 1)
        if start + 3 < len(tokens) and tokens[start + 1].value == "." and tokens[start + 2].value == "Router" and tokens[start + 3].value == "(":
            return "router", _call_end(tokens, start + 3)
    if first in router_factories and start + 1 < len(tokens) and tokens[start + 1].value == "(":
        return "router", _call_end(tokens, start + 1)
    require_end = _require_express(tokens, start)
    if require_end is not None:
        next_index = require_end + 1
        if next_index < len(tokens) and tokens[next_index].value == "(":
            return "app", _call_end(tokens, next_index)
        if next_index + 2 < len(tokens) and [token.value for token in tokens[next_index:next_index + 3]] == [".", "Router", "("]:
            return "router", _call_end(tokens, next_index + 2)
    return None, None


def _assignment_is_complete(tokens: list[Token], closing: int | None) -> bool:
    if closing is None:
        return False
    next_index = closing + 1
    if next_index >= len(tokens):
        return True
    next_token = tokens[next_index]
    if next_token.value in {";", ",", "}"}:
        return True
    # A semicolon-free declaration can end at the line break. Chained or
    # combined expressions cannot be treated as a proven constructor.
    return next_token.line > tokens[closing].line and next_token.value not in {".", "(", "[", "+", "?", "|", "&"}


def _is_function_value(tokens: list[Token], start: int) -> bool:
    if start >= len(tokens):
        return False
    index = start + (tokens[start].value == "async")
    if index >= len(tokens):
        return False
    if tokens[index].value == "function":
        return True
    if tokens[index].kind == "identifier" and index + 1 < len(tokens) and tokens[index + 1].value == "=>":
        return True
    if tokens[index].value == "(":
        closing = _match(tokens, index, "(", ")")
        if closing is None or closing + 1 >= len(tokens):
            return False
        if tokens[closing + 1].value == "=>":
            return True
        # TypeScript may annotate an arrow function's return type.
        if tokens[closing + 1].value == ":":
            for token in tokens[closing + 2:closing + 18]:
                if token.value == "=>":
                    return True
                if token.value in {";", "{", "}"}:
                    return False
    return False


def _declaration_assignment(tokens: list[Token], index: int) -> tuple[str, int] | None:
    """Find a simple variable binding and its `=`, allowing a TS type annotation."""
    if index + 2 >= len(tokens) or tokens[index].value not in _DECLARATIONS:
        return None
    name_token = tokens[index + 1]
    if name_token.kind != "identifier":
        return None
    next_index = index + 2
    if tokens[next_index].value == "=":
        return name_token.value, next_index
    if tokens[next_index].value != ":":
        return None
    for candidate in range(next_index + 1, min(len(tokens), next_index + 33)):
        value = tokens[candidate].value
        if value == "=":
            return name_token.value, candidate
        if value in {";", "=>"}:
            return None
    return None


def _split_export_names(tokens: list[Token]) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    start = 0
    for index in range(len(tokens) + 1):
        if index < len(tokens) and tokens[index].value != ",":
            continue
        part = tokens[start:index]
        if len(part) == 1 and part[0].kind == "identifier":
            entries.append((part[0].value, part[0].value))
        elif len(part) == 3 and part[0].kind == "identifier" and part[1].value == "as" and part[2].kind == "identifier":
            entries.append((part[0].value, part[2].value))
        start = index + 1
    return entries


def _split_commonjs_exports(tokens: list[Token]) -> list[tuple[str, str]]:
    """Return (local owner, exported name) for plain object properties."""
    entries: list[tuple[str, str]] = []
    start = 0
    for index in range(len(tokens) + 1):
        if index < len(tokens) and tokens[index].value != ",":
            continue
        part = tokens[start:index]
        if len(part) == 1 and part[0].kind == "identifier":
            entries.append((part[0].value, part[0].value))
        elif len(part) == 3 and part[0].kind in {"identifier", "string"} and part[1].value == ":" and part[2].kind == "identifier":
            entries.append((part[2].value, part[0].value))
        start = index + 1
    return entries


def _route_fact(
    relative_path: str, path: str, method: str, arguments: list[list[Token]],
    owner: _Owner, line: int, functions: dict[str, dict[str, object]],
) -> dict[str, object]:
    handler = _name(arguments[-1]) or "<dynamic>"
    route: dict[str, object] = {
        "path": path, "method": method.upper(), "handler": handler,
        "line": line, "kind": "route", "framework": "Express",
        "owner": owner.name, "ownerKind": owner.kind,
    }
    if handler in functions:
        route["view"] = {"path": relative_path, "name": handler, **functions[handler]}
    return route


def _function_bindings(tokens: list[Token], depths: list[int]) -> dict[str, dict[str, object]]:
    """Collect unique module-level named functions, rejecting reassigned names."""
    definitions: dict[str, list[int]] = {}
    conflicts: set[str] = set()
    for index, token in enumerate(tokens):
        if depths[index] != 0:
            continue
        value = token.value
        if value == "function":
            previous = tokens[index - 1].value if index else ""
            # Function expressions belong to their assignment target.
            if previous in {"=", ":", ",", "("}:
                continue
            name_index = index + 1 + (index + 1 < len(tokens) and tokens[index + 1].value == "*")
            if name_index < len(tokens) and tokens[name_index].kind == "identifier":
                definitions.setdefault(tokens[name_index].value, []).append(token.line)
        elif value in _DECLARATIONS and index + 1 < len(tokens) and tokens[index + 1].kind == "identifier":
            assignment = _declaration_assignment(tokens, index)
            name = tokens[index + 1].value
            if assignment is not None:
                _, equals = assignment
                if _is_function_value(tokens, equals + 1):
                    definitions.setdefault(name, []).append(token.line)
                else:
                    conflicts.add(name)
            else:
                conflicts.add(name)
        elif token.kind == "identifier" and index + 1 < len(tokens) and tokens[index + 1].value == "=":
            previous = tokens[index - 1].value if index else ""
            if previous not in _DECLARATIONS | {"."} and (index + 2 >= len(tokens) or tokens[index + 2].value != "="):
                conflicts.add(value)
    return {
        name: {"line": lines[0], "kind": "function"}
        for name, lines in definitions.items()
        if len(lines) == 1 and name not in conflicts
    }


def crawl_express_source(relative_path: str, source: bytes | str) -> dict[str, list[dict]]:
    """Return routes and router mounts proven by a single JS/TS source file.

    Route paths and mount prefixes must be plain string literals. Imported
    router mounts are candidates until a project-wide pass verifies that the
    imported module exports a Router instance.
    """
    try:
        tokens = list(tokenize(source))
        imports = extract_imports(relative_path, source)
    except (UnicodeError, ValueError) as error:
        return {"routes": [], "mounts": [], "owners": [], "exports": [], "warnings": [f"{relative_path}: {type(error).__name__}"]}

    depths = _depths(tokens)
    functions = _function_bindings(tokens, depths)
    factories: set[str] = set()
    router_factories: set[str] = set()
    imported_local: dict[str, dict[str, str]] = {}
    for imported in imports:
        if imported.get("typeOnly"):
            continue
        specifier = imported.get("specifier")
        for binding in imported.get("bindings", []):
            if binding.get("typeOnly") or not isinstance(binding.get("local"), str):
                continue
            local = binding["local"]
            exported = binding.get("imported")
            if specifier == "express":
                if exported in {"default", "*"}:
                    factories.add(local)
                elif exported == "Router":
                    router_factories.add(local)
            elif isinstance(specifier, str):
                imported_local[local] = {"specifier": specifier, "imported": str(exported)}

    owners: dict[str, _Owner] = {}
    routes: list[dict] = []
    mounts: list[dict] = []
    for index, token in enumerate(tokens):
        if depths[index] != 0:
            continue
        value = token.value
        assignment = _declaration_assignment(tokens, index) if value in _DECLARATIONS else None
        if assignment is not None:
            name, equals = assignment
            owners.pop(name, None)
            if _require_express(tokens, equals + 1) is not None:
                require_end = _require_express(tokens, equals + 1)
                if require_end is not None and _assignment_is_complete(tokens, require_end):
                    factories.add(name)
            kind, closing = _constructor(tokens, equals + 1, factories, router_factories)
            if kind and _assignment_is_complete(tokens, closing):
                owners[name] = _Owner(name, kind, token.line)
            continue
        if token.kind == "identifier" and index + 1 < len(tokens) and tokens[index + 1].value == "=":
            previous = tokens[index - 1].value if index else ""
            if previous not in _DECLARATIONS | {"."} and (index + 2 >= len(tokens) or tokens[index + 2].value != "="):
                owners.pop(value, None)
                factories.discard(value)
                router_factories.discard(value)
                imported_local.pop(value, None)
            continue
        if token.kind != "identifier" or value not in owners or index + 3 >= len(tokens):
            continue
        if tokens[index + 1].value != "." or tokens[index + 3].value != "(":
            continue
        operation = tokens[index + 2].value
        if operation not in _ROUTE_METHODS | {"use", "route"}:
            continue
        parsed = _args(tokens, index + 3)
        if parsed is None:
            continue
        arguments, closing = parsed
        owner = owners[value]
        if operation == "use":
            if len(arguments) == 1:
                prefix, target = "/", _name(arguments[0])
            elif len(arguments) == 2:
                prefix, target = _string(arguments[0]), _name(arguments[1])
            else:
                continue
            if prefix is None or target is None or (target not in owners and target not in imported_local):
                continue
            if target in owners and owners[target].kind != "router":
                continue
            mount: dict[str, object] = {
                "owner": value, "ownerKind": owner.kind, "target": target,
                "path": prefix, "line": token.line,
                "targetKind": "router" if target in owners else "import",
            }
            if target in imported_local:
                mount.update(imported_local[target])
            mounts.append(mount)
            continue
        if operation == "route":
            if len(arguments) != 1:
                continue
            path = _string(arguments[0])
            if path is None:
                continue
            cursor = closing + 1
            while cursor + 2 < len(tokens) and tokens[cursor].value == "." and tokens[cursor + 1].value in _ROUTE_METHODS and tokens[cursor + 2].value == "(":
                chained = _args(tokens, cursor + 2)
                if chained is None:
                    break
                method_arguments, method_close = chained
                if method_arguments:
                    routes.append(_route_fact(
                        relative_path, path, tokens[cursor + 1].value,
                        method_arguments, owner, tokens[cursor + 1].line, functions,
                    ))
                cursor = method_close + 1
            continue
        if len(arguments) < 2:
            continue
        path = _string(arguments[0])
        if path is None:
            continue
        routes.append(_route_fact(relative_path, path, operation, arguments[1:], owner, token.line, functions))

    exports: list[dict] = []
    for index, token in enumerate(tokens):
        if depths[index] != 0:
            continue
        if token.value == "export" and index + 2 < len(tokens) and tokens[index + 1].value in _DECLARATIONS:
            name = tokens[index + 2].value
            if name in owners:
                exports.append({"name": name, "owner": name, "ownerKind": owners[name].kind, "line": token.line})
        if token.value == "export" and index + 1 < len(tokens) and tokens[index + 1].value == "{":
            closing = _match(tokens, index + 1, "{", "}")
            if closing is not None and closing + 1 < len(tokens) and tokens[closing + 1].value != "from":
                parts = tokens[index + 2:closing]
                for part in _split_export_names(parts):
                    local, exported = part
                    if local in owners:
                        exports.append({"name": exported, "owner": local, "ownerKind": owners[local].kind, "line": token.line})
        if token.value == "export" and index + 2 < len(tokens) and tokens[index + 1].value == "default":
            name = tokens[index + 2].value
            if name in owners:
                exports.append({"name": "default", "owner": name, "ownerKind": owners[name].kind, "line": token.line})
        if token.value == "module" and index + 4 < len(tokens):
            if [part.value for part in tokens[index + 1:index + 4]] == [".", "exports", "="]:
                name = tokens[index + 4].value
                if name in owners:
                    exports.append({"name": "default", "owner": name, "ownerKind": owners[name].kind, "line": token.line})
                elif name == "{":
                    closing = _match(tokens, index + 4, "{", "}")
                    if closing is not None:
                        for local, exported in _split_commonjs_exports(tokens[index + 5:closing]):
                            if local in owners:
                                exports.append({"name": exported, "owner": local, "ownerKind": owners[local].kind, "line": token.line})
            elif index + 6 < len(tokens) and [part.value for part in tokens[index + 1:index + 4]] == [".", "exports", "."] and tokens[index + 5].value == "=":
                exported, local = tokens[index + 4].value, tokens[index + 6].value
                if tokens[index + 4].kind == "identifier" and local in owners:
                    exports.append({"name": exported, "owner": local, "ownerKind": owners[local].kind, "line": token.line})
        if token.value == "exports" and (index == 0 or tokens[index - 1].value != ".") and index + 4 < len(tokens):
            if tokens[index + 1].value == "." and tokens[index + 2].kind == "identifier" and tokens[index + 3].value == "=":
                local = tokens[index + 4].value
                if local in owners:
                    exports.append({"name": tokens[index + 2].value, "owner": local, "ownerKind": owners[local].kind, "line": token.line})
    return {
        "routes": routes,
        "mounts": mounts,
        "owners": [{"name": owner.name, "kind": owner.kind, "line": owner.line} for owner in owners.values()],
        "exports": exports,
        "warnings": [],
    }


extract_express_routes = crawl_express_source
