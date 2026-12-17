"""Read Java package, import, and top-level type declarations as source facts."""

from __future__ import annotations

from .tokens import Token, tokenize


_TYPE_KEYWORDS = {"class", "interface", "enum", "record"}


def _qualified_statement(
    tokens: list[Token], start: int, *, wildcard: bool,
) -> tuple[str, bool, int] | None:
    """Read dotted identifiers ending in a semicolon, with optional `.*`."""
    parts: list[str] = []
    index = start
    expect_identifier = True
    is_wildcard = False
    while index < len(tokens):
        token = tokens[index]
        if expect_identifier:
            if token.kind == "identifier":
                parts.append(token.value)
                expect_identifier = False
                index += 1
                continue
            if wildcard and token.value == "*" and parts:
                is_wildcard = True
                expect_identifier = False
                index += 1
                break
            return None
        if token.value == ".":
            expect_identifier = True
            index += 1
            continue
        break
    if expect_identifier or not parts or index >= len(tokens) or tokens[index].value != ";":
        return None
    return ".".join(parts), is_wildcard, index


def crawl_java_source(path: str, source: bytes | str) -> dict[str, object]:
    """Extract stable Java declarations without importing or compiling a project."""
    tokens = tokenize(source)
    packages: list[str] = []
    imports: list[dict[str, object]] = []
    types: list[dict[str, object]] = []
    warnings: list[str] = []
    depth = 0
    for index, token in enumerate(tokens):
        if token.value == "}":
            depth = max(0, depth - 1)
        if depth == 0 and token.kind == "identifier":
            previous = tokens[index - 1].value if index else ""
            if token.value == "package" and previous != ".":
                parsed = _qualified_statement(tokens, index + 1, wildcard=False)
                if parsed is not None:
                    packages.append(parsed[0])
            elif token.value == "import" and previous != ".":
                import_start = index + 1
                is_static = import_start < len(tokens) and tokens[import_start].value == "static"
                if is_static:
                    import_start += 1
                parsed = _qualified_statement(tokens, import_start, wildcard=True)
                if parsed is not None:
                    name, is_wildcard, _ = parsed
                    imports.append({
                        "name": name, "line": token.line,
                        "static": is_static, "wildcard": is_wildcard,
                    })
            elif token.value in _TYPE_KEYWORDS and previous not in {".", "@"}:
                if index + 1 < len(tokens) and tokens[index + 1].kind == "identifier":
                    types.append({
                        "name": tokens[index + 1].value,
                        "kind": token.value,
                        "line": token.line,
                    })
        if token.value == "{":
            depth += 1
    if len(packages) > 1:
        warnings.append(f"Ambiguous Java package declaration in {path}")
    return {
        "package": packages[0] if len(packages) == 1 else None,
        "imports": imports,
        "types": types,
        "warnings": warnings,
    }
