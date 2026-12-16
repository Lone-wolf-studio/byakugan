"""Extract statically named JavaScript and TypeScript module references."""

from __future__ import annotations

from .tokens import Token, tokenize


def _binding(local: str, imported: str, type_only: bool = False) -> dict[str, object]:
    return {"local": local, "imported": imported, "typeOnly": type_only}


def _named_bindings(tokens: list[Token], type_only: bool) -> list[dict[str, object]]:
    bindings: list[dict[str, object]] = []
    entry: list[Token] = []
    for token in [*tokens, Token("punct", ",", tokens[-1].line if tokens else 1)]:
        if token.value != ",":
            entry.append(token)
            continue
        if not entry:
            continue
        entry_type_only = type_only
        if len(entry) > 1 and entry[0].value == "type" and entry[1].value != "as":
            entry_type_only = True
            entry = entry[1:]
        if entry and entry[0].kind in {"identifier", "string"}:
            imported = entry[0].value
            if len(entry) == 1 and entry[0].kind == "identifier":
                bindings.append(_binding(imported, imported, entry_type_only))
            elif len(entry) == 3 and entry[1].value == "as" and entry[2].kind == "identifier":
                bindings.append(_binding(entry[2].value, imported, entry_type_only))
        entry = []
    return bindings


def _import_bindings(clause: list[Token], type_only: bool) -> list[dict[str, object]]:
    bindings: list[dict[str, object]] = []
    index = 0
    if clause and clause[0].kind == "identifier" and clause[0].value not in {"type", "from", "as"}:
        bindings.append(_binding(clause[0].value, "default", type_only))
        index = 1
    while index < len(clause):
        token = clause[index]
        if token.value == "*" and index + 2 < len(clause):
            if clause[index + 1].value == "as" and clause[index + 2].kind == "identifier":
                bindings.append(_binding(clause[index + 2].value, "*", type_only))
                index += 3
                continue
        if token.value == "{":
            end = index + 1
            while end < len(clause) and clause[end].value != "}":
                end += 1
            if end < len(clause):
                bindings.extend(_named_bindings(clause[index + 1:end], type_only))
                index = end + 1
                continue
        index += 1
    return bindings


def _find_from(tokens: list[Token], start: int) -> int | None:
    """Find a top-level `from` in one import/export clause."""
    braces = 0
    for index in range(start, min(len(tokens), start + 256)):
        token = tokens[index]
        if token.value == "{":
            braces += 1
        elif token.value == "}":
            braces -= 1
            if braces < 0:
                return None
        elif braces == 0:
            if token.value == ";":
                return None
            if token.value == "from":
                return index
            if index > start and token.value in {"import", "export"}:
                return None
    return None


def _require_bindings(tokens: list[Token], index: int) -> list[dict[str, object]]:
    if index < 3 or tokens[index - 1].value != "=":
        return []
    previous = tokens[index - 2]
    if previous.kind == "identifier" and tokens[index - 3].value in {"const", "let", "var", "import"}:
        return [_binding(previous.value, "*")]
    if previous.value != "}":
        return []
    depth = 1
    opening = index - 3
    while opening >= 0:
        if tokens[opening].value == "}":
            depth += 1
        elif tokens[opening].value == "{":
            depth -= 1
            if depth == 0:
                break
        opening -= 1
    if opening <= 0 or tokens[opening - 1].value not in {"const", "let", "var"}:
        return []
    return _destructured_bindings(tokens[opening + 1:index - 2])


def _destructured_bindings(tokens: list[Token]) -> list[dict[str, object]]:
    bindings: list[dict[str, object]] = []
    entry: list[Token] = []
    for token in [*tokens, Token("punct", ",", tokens[-1].line if tokens else 1)]:
        if token.value != ",":
            entry.append(token)
            continue
        if len(entry) == 1 and entry[0].kind == "identifier":
            bindings.append(_binding(entry[0].value, entry[0].value))
        elif len(entry) == 3 and entry[0].kind in {"identifier", "string"}:
            if entry[1].value == ":" and entry[2].kind == "identifier":
                bindings.append(_binding(entry[2].value, entry[0].value))
        entry = []
    return bindings


def _fact(
    specifier: str,
    kind: str,
    line: int,
    type_only: bool = False,
    bindings: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "specifier": specifier,
        "kind": kind,
        "line": line,
        "typeOnly": type_only,
        "bindings": bindings or [],
    }


def extract_imports(path: str, source: bytes | str) -> list[dict[str, object]]:
    """List module references whose specifiers are plain string literals.

    `path` is accepted for the crawler interface; resolution is deliberately
    separate so callers can supply the complete project file inventory.
    """
    tokens = tokenize(source)
    facts: list[dict[str, object]] = []
    for index, token in enumerate(tokens):
        if token.kind != "identifier":
            continue
        if index and tokens[index - 1].value == ".":
            continue
        if token.value == "import":
            if index + 1 >= len(tokens):
                continue
            next_token = tokens[index + 1]
            if next_token.kind == "string":
                facts.append(_fact(next_token.value, "side-effect", token.line))
                continue
            if next_token.value == "(":
                if index + 3 < len(tokens) and tokens[index + 2].kind == "string":
                    if tokens[index + 3].value == ")":
                        facts.append(_fact(tokens[index + 2].value, "dynamic-import", token.line))
                continue
            if next_token.value in {".", ":"}:
                continue
            start = index + 1
            type_only = tokens[start].value == "type"
            if type_only:
                start += 1
            from_index = _find_from(tokens, start)
            if from_index is None or from_index + 1 >= len(tokens):
                continue
            specifier = tokens[from_index + 1]
            if specifier.kind != "string":
                continue
            bindings = _import_bindings(tokens[start:from_index], type_only)
            facts.append(_fact(
                specifier.value, "import", token.line,
                type_only or bool(bindings) and all(item["typeOnly"] for item in bindings),
                bindings,
            ))
        elif token.value == "export":
            if index + 1 >= len(tokens):
                continue
            start = index + 1
            type_only = tokens[start].value == "type"
            if type_only:
                start += 1
            if start >= len(tokens) or tokens[start].value not in {"*", "{"}:
                continue
            from_index = _find_from(tokens, start)
            if from_index is None or from_index + 1 >= len(tokens):
                continue
            specifier = tokens[from_index + 1]
            if specifier.kind != "string":
                continue
            exported: list[dict[str, object]] = []
            if tokens[start].value == "{":
                closing = start + 1
                while closing < from_index and tokens[closing].value != "}":
                    closing += 1
                if closing < from_index:
                    exported = _named_bindings(tokens[start + 1:closing], type_only)
                    type_only = type_only or bool(exported) and all(item["typeOnly"] for item in exported)
            elif tokens[start].value == "*" and from_index == start + 1:
                exported = [_binding("*", "*", type_only)]
            facts.append(_fact(specifier.value, "export-from", token.line, type_only, exported))
        elif token.value == "require":
            if index + 3 >= len(tokens) or tokens[index + 1].value != "(":
                continue
            if tokens[index + 2].kind != "string" or tokens[index + 3].value != ")":
                continue
            facts.append(_fact(
                tokens[index + 2].value, "require", token.line,
                bindings=_require_bindings(tokens, index),
            ))
    return facts
