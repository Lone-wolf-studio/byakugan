"""Read literal Spring MVC controller routes without compiling Java code."""

from __future__ import annotations

from dataclasses import dataclass

from ...shared.tokens import Token, tokenize


_MAPPINGS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE",
}
_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"}
_OPEN = {"(": ")", "{": "}", "[": "]"}
_SPRING_ANNOTATIONS = {
    "Controller": "org.springframework.stereotype.Controller",
    **{
        name: f"org.springframework.web.bind.annotation.{name}"
        for name in ("RestController", "RequestMapping", *_MAPPINGS)
    },
}


@dataclass(frozen=True)
class _Annotation:
    name: str
    qualified_name: str
    args: tuple[Token, ...]
    line: int


def _match(tokens: list[Token], start: int, opening: str, closing: str) -> int | None:
    if start >= len(tokens) or tokens[start].kind != "punct" or tokens[start].value != opening:
        return None
    depth = 0
    for index in range(start, len(tokens)):
        value = tokens[index].value
        if tokens[index].kind != "punct":
            continue
        if value == opening:
            depth += 1
        elif value == closing:
            depth -= 1
            if depth == 0:
                return index
    return None


def _annotation(tokens: list[Token], start: int) -> tuple[_Annotation, int] | None:
    if start + 1 >= len(tokens) or tokens[start].kind != "punct" or tokens[start].value != "@":
        return None
    index = start + 1
    if tokens[index].kind != "identifier":
        return None
    parts = [tokens[index].value]
    index += 1
    while index + 1 < len(tokens) and tokens[index].kind == "punct" and tokens[index].value == "." and tokens[index + 1].kind == "identifier":
        parts.append(tokens[index + 1].value)
        index += 2
    args: tuple[Token, ...] = ()
    if index < len(tokens) and tokens[index].kind == "punct" and tokens[index].value == "(":
        closing = _match(tokens, index, "(", ")")
        if closing is None:
            return None
        args = tuple(tokens[index + 1:closing])
        index = closing + 1
    return _Annotation(parts[-1], ".".join(parts), args, tokens[start].line), index


def _explicit_imports(tokens: list[Token]) -> dict[str, set[str]]:
    """Remember imported annotation names that have an explicit source package."""
    imports: dict[str, set[str]] = {}
    index = 0
    while index < len(tokens):
        if tokens[index].kind != "identifier" or tokens[index].value != "import":
            index += 1
            continue
        index += 1
        if index < len(tokens) and tokens[index].kind == "identifier" and tokens[index].value == "static":
            index += 1
            while index < len(tokens) and tokens[index].value != ";":
                index += 1
            continue
        parts: list[str] = []
        while index < len(tokens) and tokens[index].kind == "identifier":
            parts.append(tokens[index].value)
            index += 1
            if index < len(tokens) and tokens[index].kind == "punct" and tokens[index].value == ".":
                index += 1
            else:
                break
        if index < len(tokens) and tokens[index].kind == "punct" and tokens[index].value == ";" and parts:
            imports.setdefault(parts[-1], set()).add(".".join(parts))
        while index < len(tokens) and tokens[index].value != ";":
            index += 1
        index += 1
    return imports


def _spring_annotation(annotation: _Annotation, imports: dict[str, set[str]]) -> bool:
    expected = _SPRING_ANNOTATIONS.get(annotation.name)
    if expected is None:
        return False
    if "." in annotation.qualified_name:
        return annotation.qualified_name == expected
    explicit = imports.get(annotation.name)
    return explicit is None or explicit == {expected}


def _split_top(tokens: list[Token]) -> list[list[Token]] | None:
    if not tokens:
        return []
    stack: list[str] = []
    parts: list[list[Token]] = []
    start = 0
    for index, token in enumerate(tokens):
        value = token.value
        if token.kind != "punct":
            continue
        if value in _OPEN:
            stack.append(_OPEN[value])
        elif value in _OPEN.values():
            if not stack or value != stack.pop():
                return None
        elif value == "," and not stack:
            parts.append(tokens[start:index])
            start = index + 1
    if stack:
        return None
    parts.append(tokens[start:])
    return parts


def _attributes(args: tuple[Token, ...]) -> tuple[dict[str, list[list[Token]]], list[list[Token]]] | None:
    parts = _split_top(list(args))
    if parts is None:
        return None
    named: dict[str, list[list[Token]]] = {}
    positional: list[list[Token]] = []
    for part in parts:
        if not part:
            return None
        if len(part) >= 3 and part[0].kind == "identifier" and part[1].kind == "punct" and part[1].value == "=":
            named.setdefault(part[0].value, []).append(part[2:])
        else:
            positional.append(part)
    return named, positional


def _literals(tokens: list[Token], kind: str) -> list[str] | None:
    if len(tokens) == 1 and tokens[0].kind == kind:
        return [tokens[0].value]
    if len(tokens) >= 3 and tokens[0].kind == "punct" and tokens[0].value == "{" and _match(tokens, 0, "{", "}") == len(tokens) - 1:
        parts = _split_top(tokens[1:-1])
        if parts is None or any(len(part) != 1 or part[0].kind != kind for part in parts):
            return None
        return [part[0].value for part in parts]
    return None


def _paths(annotation: _Annotation) -> list[str] | None:
    if not annotation.args:
        return [""]
    parsed = _attributes(annotation.args)
    if parsed is None:
        return None
    named, positional = parsed
    candidates = named.get("path", []) + named.get("value", []) + positional
    if not candidates:
        return [""]
    if len(candidates) != 1:
        return None
    return _literals(candidates[0], "string")


def _request_method(tokens: list[Token]) -> str | None:
    if (len(tokens) >= 3 and tokens[-3].kind == "identifier" and tokens[-3].value == "RequestMethod"
            and tokens[-2].kind == "punct" and tokens[-2].value == "."
            and tokens[-1].kind == "identifier" and tokens[-1].value in _HTTP_METHODS):
        return tokens[-1].value
    return None


def _methods(annotation: _Annotation) -> list[str] | None:
    if annotation.name in _MAPPINGS:
        return [_MAPPINGS[annotation.name]]
    parsed = _attributes(annotation.args)
    if parsed is None:
        return None
    named, _ = parsed
    values = named.get("method", [])
    if not values:
        return ["ANY"]
    if len(values) != 1:
        return None
    expression = values[0]
    if expression and expression[0].kind == "punct" and expression[0].value == "{" and _match(expression, 0, "{", "}") == len(expression) - 1:
        parts = _split_top(expression[1:-1])
    else:
        parts = [expression]
    if parts is None or not parts:
        return None
    methods = [_request_method(part) for part in parts]
    return [method for method in methods if method is not None] if all(methods) else None


def _mapping(annotation: _Annotation) -> tuple[list[str], list[str]] | None:
    if annotation.name != "RequestMapping" and annotation.name not in _MAPPINGS:
        return None
    paths, methods = _paths(annotation), _methods(annotation)
    if paths is None or methods is None or not paths or not methods:
        return None
    return paths, methods


def _join_path(prefix: str, suffix: str) -> str:
    if not prefix and not suffix:
        return "/"
    if not prefix:
        return "/" + suffix.lstrip("/")
    prefix = "/" + prefix.lstrip("/")
    if not suffix:
        return prefix
    return prefix.rstrip("/") + "/" + suffix.lstrip("/")


def _body_start(tokens: list[Token], start: int, limit: int) -> int | None:
    """Find a class or method body after a declaration header."""
    parens = brackets = 0
    for index in range(start, limit):
        if tokens[index].kind != "punct":
            continue
        value = tokens[index].value
        if value == "(":
            parens += 1
        elif value == ")":
            parens -= 1
        elif value == "[":
            brackets += 1
        elif value == "]":
            brackets -= 1
        elif not parens and not brackets:
            if value == "{":
                return index
            if value in {";", "="}:
                return None
    return None


def _method_end(tokens: list[Token], start: int, limit: int) -> int | None:
    for index in range(start, min(limit, start + 128)):
        if tokens[index].kind == "punct" and tokens[index].value in {"{", ";", "="}:
            return index
    return None


def _routes_in_controller(
    relative_path: str, tokens: list[Token], opening: int, closing: int,
    class_name: str, class_annotations: list[_Annotation], imports: dict[str, set[str]],
) -> list[dict[str, object]]:
    class_mappings = [
        item for item in class_annotations
        if item.name == "RequestMapping" and _spring_annotation(item, imports)
    ]
    if len(class_mappings) > 1:
        return []
    if class_mappings:
        class_mapping = _mapping(class_mappings[0])
        if class_mapping is None:
            return []
        prefixes, class_methods = class_mapping
    else:
        prefixes, class_methods = [""], ["ANY"]

    routes: list[dict[str, object]] = []
    pending: list[_Annotation] = []
    index = opening + 1
    while index < closing:
        token = tokens[index]
        if token.kind == "punct" and token.value == "@":
            parsed = _annotation(tokens, index)
            if parsed is not None:
                annotation, index = parsed
                pending.append(annotation)
                continue
        if token.kind == "punct" and token.value == "(":
            paren_end = _match(tokens, index, "(", ")")
            if paren_end is None or paren_end >= closing:
                break
            end = _method_end(tokens, paren_end + 1, closing)
            mappings = [
                item for item in pending
                if (item.name == "RequestMapping" or item.name in _MAPPINGS)
                and _spring_annotation(item, imports)
            ]
            method_name = tokens[index - 1] if index > opening + 1 else None
            if (
                len(mappings) == 1 and end is not None and tokens[end].value != "="
                and method_name is not None and method_name.kind == "identifier"
                and (tokens[index - 2].kind != "punct" or tokens[index - 2].value != ".")
            ):
                mapping = _mapping(mappings[0])
                if mapping is not None:
                    paths, methods = mapping
                    for prefix in prefixes:
                        for path in paths:
                            for method in methods:
                                effective = class_methods if method == "ANY" else [method]
                                for selected in effective:
                                    if class_methods != ["ANY"] and selected not in class_methods:
                                        continue
                                    routes.append({
                                        "path": _join_path(prefix, path),
                                        "method": selected,
                                        "handler": f"{class_name}.{method_name.value}",
                                        "line": mappings[0].line,
                                        "kind": "route",
                                        "framework": "Spring Boot",
                                        "controller": class_name,
                                        "view": {
                                            "path": relative_path,
                                            "name": method_name.value,
                                            "line": method_name.line,
                                            "kind": "method",
                                            "class": class_name,
                                        },
                                    })
            pending.clear()
            if end is not None and tokens[end].value == "{":
                method_close = _match(tokens, end, "{", "}")
                index = method_close + 1 if method_close is not None else closing
            elif end is not None:
                index = end + 1
            else:
                index = paren_end + 1
            continue
        if token.kind == "punct" and token.value == "{":
            body_close = _match(tokens, index, "{", "}")
            pending.clear()
            index = body_close + 1 if body_close is not None else closing
            continue
        if token.kind == "punct" and token.value in {";", "="}:
            pending.clear()
        index += 1
    return routes


def crawl_springboot_source(relative_path: str, source: bytes | str) -> dict[str, object]:
    """Find literal routes in annotated Spring MVC controllers."""
    tokens = tokenize(source)
    imports = _explicit_imports(tokens)
    controllers: list[dict[str, object]] = []
    routes: list[dict[str, object]] = []
    pending: list[_Annotation] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.kind == "punct" and token.value == "@":
            parsed = _annotation(tokens, index)
            if parsed is not None:
                annotation, index = parsed
                pending.append(annotation)
                continue
        if token.kind == "identifier" and token.value in {"class", "record", "interface", "enum"} and index + 1 < len(tokens):
            name = tokens[index + 1]
            opening = _body_start(tokens, index + 2, len(tokens))
            if name.kind == "identifier" and opening is not None:
                closing = _match(tokens, opening, "{", "}")
                if closing is not None:
                    if token.value in {"class", "record"} and any(
                        item.name in {"Controller", "RestController"}
                        and _spring_annotation(item, imports) for item in pending
                    ):
                        controllers.append({"name": name.value, "line": token.line})
                        routes.extend(_routes_in_controller(
                            relative_path, tokens, opening, closing, name.value, pending, imports,
                        ))
                    pending.clear()
                    index = closing + 1
                    continue
        if token.kind == "punct" and token.value == ";":
            pending.clear()
        index += 1
    return {"controllers": controllers, "routes": routes, "warnings": []}
