"""Find React components and literal React Router routes without running JavaScript."""

from __future__ import annotations

from collections import Counter

from byakugan.javascript.shared.imports_crawler import extract_imports
from byakugan.javascript.shared.tokens import Token, tokenize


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


def _name(token: Token) -> bool:
    return token.kind == "identifier" and bool(token.value) and token.value[0].isupper()


def _jsx_opening(tokens: list[Token], start: int) -> tuple[str, dict[str, list[list[Token]]], int] | None:
    """Read an opening JSX tag and its attributes, ignoring expressions in braces."""
    if start + 2 >= len(tokens) or tokens[start].value != "<":
        return None
    name = tokens[start + 1]
    if (name.kind != "identifier" or tokens[start + 2].value not in {"/", ">", ".", "{"}
            and tokens[start + 2].kind != "identifier"):
        return None
    # Qualified tags are not statically linked to a component binding here.
    if tokens[start + 2].value == ".":
        return None
    attributes: dict[str, list[list[Token]]] = {}
    index = start + 2
    while index < len(tokens):
        value = tokens[index].value
        if value == ">":
            return name.value, attributes, index
        if value == "/" and index + 1 < len(tokens) and tokens[index + 1].value == ">":
            return name.value, attributes, index + 1
        if value == "{" and index + 1 < len(tokens):
            end = _match(tokens, index, "{", "}")
            if end is None:
                return None
            if any(token.value == "..." for token in tokens[index + 1:end]):
                attributes.setdefault("...", []).append(tokens[index:end + 1])
            index = end + 1
            continue
        if tokens[index].kind != "identifier":
            return None
        key = tokens[index].value
        index += 1
        while (index + 1 < len(tokens) and tokens[index].value == "-"
               and tokens[index + 1].kind == "identifier"):
            key += "-" + tokens[index + 1].value
            index += 2
        if index < len(tokens) and tokens[index].value == "=":
            index += 1
            if index >= len(tokens):
                return None
            if tokens[index].value == "{":
                end = _match(tokens, index, "{", "}")
                if end is None:
                    return None
                attribute = tokens[index:end + 1]
                index = end + 1
            else:
                attribute = tokens[index:index + 1]
                index += 1
        else:
            attribute = []
        attributes.setdefault(key, []).append(attribute)
    return None


def _component_expression(tokens: list[Token]) -> str | None:
    """Accept a single, static JSX element such as ``<Home />``."""
    while len(tokens) >= 2 and (tokens[0].value, tokens[-1].value) in {("{", "}"), ("(", ")")}:
        opening, closing = tokens[0].value, tokens[-1].value
        if _match(tokens, 0, opening, closing) != len(tokens) - 1:
            break
        tokens = tokens[1:-1]
    if len(tokens) < 4 or tokens[0].value != "<" or not _name(tokens[1]):
        return None
    opening = _jsx_opening(tokens, 0)
    if opening is None or opening[2] != len(tokens) - 1:
        return None
    if tokens[-2].value != "/":
        return None
    return opening[0]


def _has_jsx_return(tokens: list[Token], *, block: bool) -> bool:
    if not block:
        return _component_expression(tokens) is not None or _jsx_return_start(tokens, 0)
    return any(tokens[index].value == "return" and _jsx_return_start(tokens, index + 1)
               for index in range(len(tokens)))


def _jsx_return_start(tokens: list[Token], start: int) -> bool:
    while start < len(tokens) and tokens[start].value == "(":
        start += 1
    if (start + 1 < len(tokens) and tokens[start].value == "<"
            and tokens[start + 1].value == ">"):
        return any(
            [token.value for token in tokens[index:index + 3]] == ["<", "/", ">"]
            for index in range(start + 2, len(tokens) - 2)
        )
    return start < len(tokens) and _jsx_opening(tokens, start) is not None


def _jsx_uses(tokens: list[Token]) -> list[str]:
    uses: set[str] = set()
    for index, token in enumerate(tokens):
        if token.value != "<":
            continue
        opening = _jsx_opening(tokens, index)
        if opening is not None and _name(tokens[index + 1]):
            uses.add(opening[0])
    return sorted(uses)


def _declaration_end(tokens: list[Token], start: int) -> int:
    """Find the end of an arrow initializer, including multiline JSX."""
    parens = brackets = braces = 0
    first_line = tokens[start].line
    for index in range(start, len(tokens)):
        value = tokens[index].value
        if index > start and parens == brackets == braces == 0:
            if value == ";":
                return index
            if value in {"const", "let", "function", "export", "class", "import"} and tokens[index].line > first_line:
                return index
        if value == "(":
            parens += 1
        elif value == ")":
            parens -= 1
        elif value == "[":
            brackets += 1
        elif value == "]":
            brackets -= 1
        elif value == "{":
            braces += 1
        elif value == "}":
            braces -= 1
    return len(tokens)


def _components(relative_path: str, tokens: list[Token]) -> list[dict[str, object]]:
    components: list[dict[str, object]] = []
    for index, token in enumerate(tokens):
        if token.value == "function" and index + 2 < len(tokens) and _name(tokens[index + 1]):
            name = tokens[index + 1]
            if tokens[index + 2].value != "(":
                continue
            params_end = _match(tokens, index + 2, "(", ")")
            if params_end is None:
                continue
            body_start = next((pos for pos in range(params_end + 1, min(params_end + 40, len(tokens)))
                               if tokens[pos].value in {"{", ";"}), None)
            if body_start is None or tokens[body_start].value != "{":
                continue
            body_end = _match(tokens, body_start, "{", "}")
            if body_end is None or not _has_jsx_return(tokens[body_start + 1:body_end], block=True):
                continue
            uses = [used for used in _jsx_uses(tokens[body_start + 1:body_end]) if used != name.value]
            components.append({"name": name.value, "path": relative_path, "line": name.line, "uses": uses})
        elif token.value in {"const", "let"} and index + 2 < len(tokens) and _name(tokens[index + 1]):
            name = tokens[index + 1]
            end = _declaration_end(tokens, index + 2)
            assignment = next((pos for pos in range(index + 2, end) if tokens[pos].value == "="), None)
            if assignment is None:
                continue
            arrow = next((pos for pos in range(assignment + 1, end) if tokens[pos].value == "=>"), None)
            if arrow is None:
                continue
            body = tokens[arrow + 1:end]
            block = bool(body and body[0].value == "{")
            if block:
                body_end = _match(body, 0, "{", "}")
                if body_end is None:
                    continue
                body = body[1:body_end]
            if not _has_jsx_return(body, block=block):
                continue
            uses = [used for used in _jsx_uses(body) if used != name.value]
            components.append({"name": name.value, "path": relative_path, "line": name.line, "uses": uses})
    return components


def _exports(tokens: list[Token], components: list[dict[str, object]]) -> list[dict[str, object]]:
    """Find ESM export names that point to one local JSX component."""
    counts = Counter(component["name"] for component in components)
    local = {name for name, count in counts.items() if count == 1}
    exports: list[dict[str, object]] = []

    def add(exported: str, component: str, line: int) -> None:
        if component in local:
            exports.append({"name": exported, "component": component, "line": line})

    braces = parens = brackets = 0
    for index, token in enumerate(tokens):
        if token.value == "{":
            braces += 1
        elif token.value == "}":
            braces -= 1
        elif token.value == "(":
            parens += 1
        elif token.value == ")":
            parens -= 1
        elif token.value == "[":
            brackets += 1
        elif token.value == "]":
            brackets -= 1
        if (token.value != "export" or index + 1 >= len(tokens)
                or braces != 0 or parens != 0 or brackets != 0):
            continue
        next_index = index + 1
        default = tokens[next_index].value == "default"
        if default:
            next_index += 1
        if next_index >= len(tokens):
            continue
        declaration = tokens[next_index].value
        if declaration == "async" and next_index + 1 < len(tokens):
            next_index += 1
            declaration = tokens[next_index].value
        if declaration in {"function", "const", "let"} and next_index + 1 < len(tokens):
            candidate = tokens[next_index + 1]
            if candidate.kind == "identifier":
                add("default" if default else candidate.value, candidate.value, token.line)
            continue
        if default:
            candidate = tokens[next_index]
            after = tokens[next_index + 1] if next_index + 1 < len(tokens) else None
            if (candidate.kind == "identifier" and (after is None or after.value == ";"
                    or after.line > candidate.line)):
                add("default", candidate.value, token.line)
            continue
        if declaration != "{":
            continue
        end = _match(tokens, next_index, "{", "}")
        if end is None or end + 1 < len(tokens) and tokens[end + 1].value == "from":
            continue
        start = next_index + 1
        for position in range(start, end + 1):
            if position != end and tokens[position].value != ",":
                continue
            entry = tokens[start:position]
            if len(entry) == 1 and entry[0].kind == "identifier":
                add(entry[0].value, entry[0].value, token.line)
            elif (len(entry) == 3 and entry[0].kind == "identifier"
                  and entry[1].value == "as" and entry[2].kind == "identifier"):
                add(entry[2].value, entry[0].value, token.line)
            start = position + 1
    return sorted(exports, key=lambda item: (item["line"], item["name"], item["component"]))


def _router_imports(relative_path: str, source: str) -> tuple[set[str], set[str]]:
    route_tags: set[str] = set()
    router_factories: set[str] = set()
    for fact in extract_imports(relative_path, source):
        if fact["specifier"] not in {"react-router", "react-router-dom"} or fact.get("typeOnly"):
            continue
        for binding in fact["bindings"]:
            if binding.get("typeOnly"):
                continue
            if binding["imported"] == "Route":
                route_tags.add(binding["local"])
            elif binding["imported"] == "createBrowserRouter":
                router_factories.add(binding["local"])
    return route_tags, router_factories


def _object_fields(tokens: list[Token], start: int) -> tuple[dict[str, list[list[Token]]], int] | None:
    end = _match(tokens, start, "{", "}")
    if end is None:
        return None
    fields: dict[str, list[list[Token]]] = {}
    part_start = start + 1
    index = part_start
    while index <= end:
        if index == end or tokens[index].value == ",":
            part = tokens[part_start:index]
            if part:
                if part[0].value == "...":
                    fields.setdefault("...", []).append(part)
                elif len(part) >= 3 and part[0].kind in {"identifier", "string"} and part[1].value == ":":
                    fields.setdefault(part[0].value, []).append(part[2:])
            part_start = index + 1
        elif tokens[index].value in {"{", "[", "("}:
            pair = {"{": "}", "[": "]", "(": ")"}[tokens[index].value]
            nested_end = _match(tokens, index, tokens[index].value, pair)
            if nested_end is None:
                return None
            index = nested_end
        index += 1
    return fields, end


def _route_from_fields(
    fields: dict[str, list[list[Token]]], line: int, relative_path: str,
    unique_components: dict[str, dict[str, object]],
) -> dict[str, object] | None:
    if "..." in fields or len(fields.get("path", [])) != 1:
        return None
    path_tokens = fields["path"][0]
    if len(path_tokens) != 1 or path_tokens[0].kind != "string":
        return None
    target: str | None = None
    if len(fields.get("element", [])) == 1:
        target = _component_expression(fields["element"][0])
    if target is None and len(fields.get("Component", [])) == 1:
        component_tokens = fields["Component"][0]
        if len(component_tokens) == 3 and (component_tokens[0].value, component_tokens[2].value) == ("{", "}"):
            component_tokens = component_tokens[1:2]
        if len(component_tokens) == 1 and _name(component_tokens[0]):
            target = component_tokens[0].value
    if target is None:
        return None
    route: dict[str, object] = {
        "path": path_tokens[0].value, "method": "VIEW", "handler": target,
        "line": line, "kind": "route", "framework": "React Router",
    }
    if target in unique_components:
        component = unique_components[target]
        route["view"] = {"path": relative_path, "name": target,
                         "line": component["line"], "kind": "component"}
    return route


def _routes(
    relative_path: str, source: str, tokens: list[Token], components: list[dict[str, object]],
) -> list[dict[str, object]]:
    counts = Counter(component["name"] for component in components)
    unique = {component["name"]: component for component in components if counts[component["name"]] == 1}
    route_tags, router_factories = _router_imports(relative_path, source)
    routes: list[dict[str, object]] = []
    for index, token in enumerate(tokens):
        if token.value == "<" and route_tags:
            opening = _jsx_opening(tokens, index)
            if opening is None or opening[0] not in route_tags:
                continue
            attributes = opening[1]
            route = _route_from_fields(attributes, token.line, relative_path, unique)
            if route is not None:
                routes.append(route)
        if (token.value not in router_factories or index + 2 >= len(tokens)
                or tokens[index + 1].value != "(" or tokens[index + 2].value != "["
                or (index > 0 and tokens[index - 1].value == ".")):
            continue
        call_end = _match(tokens, index + 1, "(", ")")
        array_end = _match(tokens, index + 2, "[", "]")
        if call_end is None or array_end is None or array_end >= call_end:
            continue
        for object_start in range(index + 3, array_end):
            if tokens[object_start].value != "{":
                continue
            parsed = _object_fields(tokens, object_start)
            if parsed is None or parsed[1] >= array_end:
                continue
            route = _route_from_fields(parsed[0], tokens[object_start].line, relative_path, unique)
            if route is not None:
                routes.append(route)
    return sorted(routes, key=lambda item: (item["line"], item["path"], item["handler"]))


def extract_react(relative_path: str, source: str | bytes) -> dict[str, list[dict[str, object]]]:
    """Return local JSX components, ESM exports, and React Router routes."""
    if isinstance(source, bytes):
        source = source.decode("utf-8", errors="replace")
    tokens = tokenize(source)
    components = _components(relative_path, tokens)
    return {
        "components": components,
        "exports": _exports(tokens, components),
        "routes": _routes(relative_path, source, tokens, components),
    }
