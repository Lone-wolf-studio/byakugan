"""Conservative source facts for Jakarta Persistence entities and repositories."""

from __future__ import annotations

from dataclasses import dataclass

from ...shared.tokens import Token, tokenize


_RELATIONSHIPS = {"OneToOne", "OneToMany", "ManyToOne", "ManyToMany"}
_COLLECTION_RELATIONSHIPS = {"OneToMany", "ManyToMany"}
_COLLECTION_TYPES = {"Collection", "List", "Set", "SortedSet"}
_REPOSITORY_TYPES = {"JpaRepository", "CrudRepository"}
_MODIFIERS = {
    "public", "protected", "private", "abstract", "final", "static",
    "transient", "volatile", "synchronized", "native", "strictfp", "sealed",
    "non", "default",
}


@dataclass(frozen=True)
class _Annotation:
    name: str
    arguments: tuple[Token, ...]
    line: int


def _match(tokens: list[Token], start: int, opening: str, closing: str) -> int | None:
    if start >= len(tokens) or tokens[start].value != opening:
        return None
    depth = 0
    for index in range(start, len(tokens)):
        if tokens[index].value == opening:
            depth += 1
        elif tokens[index].value == closing:
            depth -= 1
            if depth == 0:
                return index
    return None


def _annotation(tokens: list[Token], start: int) -> tuple[_Annotation, int] | None:
    if tokens[start].value != "@" or start + 1 >= len(tokens):
        return None
    index = start + 1
    if tokens[index].kind != "identifier":
        return None
    parts = [tokens[index].value]
    index += 1
    while index + 1 < len(tokens) and tokens[index].value == "." and tokens[index + 1].kind == "identifier":
        parts.append(tokens[index + 1].value)
        index += 2
    arguments: tuple[Token, ...] = ()
    if index < len(tokens) and tokens[index].value == "(":
        closing = _match(tokens, index, "(", ")")
        if closing is None:
            return None
        arguments = tuple(tokens[index + 1:closing])
        index = closing + 1
    return _Annotation(parts[-1], arguments, tokens[start].line), index


def _qualified_identifier(tokens: list[Token]) -> str | None:
    if not tokens or tokens[0].kind != "identifier":
        return None
    parts = [tokens[0].value]
    for index in range(1, len(tokens), 2):
        if index + 1 >= len(tokens) or tokens[index].value != "." or tokens[index + 1].kind != "identifier":
            return None
        parts.append(tokens[index + 1].value)
    return ".".join(parts)


def _target_entity(arguments: tuple[Token, ...]) -> str | None:
    """Read a literal targetEntity = User.class annotation argument."""
    for index in range(len(arguments) - 3):
        if arguments[index].value != "targetEntity" or arguments[index + 1].value != "=":
            continue
        end = index + 2
        while end + 1 < len(arguments):
            if arguments[end].value == "." and arguments[end + 1].value == "class":
                return _qualified_identifier(list(arguments[index + 2:end]))
            end += 1
    return None


def _type_target(type_tokens: list[Token], relationship: str) -> str | None:
    if relationship in _COLLECTION_RELATIONSHIPS:
        opening = next((index for index, token in enumerate(type_tokens) if token.value == "<"), None)
        if opening is None:
            return None
        closing = _match(type_tokens, opening, "<", ">")
        if closing is None:
            return None
        collection = _qualified_identifier(type_tokens[:opening])
        if collection is None or collection.split(".")[-1] not in _COLLECTION_TYPES:
            return None
        parameter = type_tokens[opening + 1:closing]
        if any(token.value in {",", "?", "<", ">"} for token in parameter):
            return None
        return _qualified_identifier(parameter)
    return _qualified_identifier(type_tokens)


def _member_segments(tokens: list[Token]) -> list[list[Token]]:
    """Split class members at top-level semicolons, skipping method bodies."""
    segments: list[list[Token]] = []
    start = index = 0
    parentheses = brackets = 0
    while index < len(tokens):
        token = tokens[index]
        if token.value == "(":
            parentheses += 1
        elif token.value == ")":
            parentheses = max(parentheses - 1, 0)
        elif token.value == "[":
            brackets += 1
        elif token.value == "]":
            brackets = max(brackets - 1, 0)
        elif token.value == "{":
            closing = _match(tokens, index, "{", "}")
            if closing is None:
                break
            if parentheses == 0 and brackets == 0 and "=" not in [part.value for part in tokens[start:index]]:
                start = closing + 1
            index = closing + 1
            continue
        elif token.value == ";" and parentheses == 0 and brackets == 0:
            if start < index:
                segments.append(tokens[start:index])
            start = index + 1
        index += 1
    return segments


def _field(segment: list[Token]) -> tuple[dict[str, object], list[_Annotation], list[Token]] | None:
    annotations: list[_Annotation] = []
    modifiers: set[str] = set()
    index = 0
    while index < len(segment):
        if segment[index].value == "@":
            parsed = _annotation(segment, index)
            if parsed is None:
                return None
            annotation, index = parsed
            annotations.append(annotation)
        elif segment[index].value in _MODIFIERS:
            modifiers.add(segment[index].value)
            index += 1
        else:
            break
    if "static" in modifiers or "transient" in modifiers or any(item.name == "Transient" for item in annotations):
        return None
    remainder = segment[index:]
    if not remainder or remainder[0].value in {"class", "interface", "enum", "record"}:
        return None
    equals = next((pos for pos, token in enumerate(remainder) if token.value == "="), len(remainder))
    declaration = remainder[:equals]
    if not declaration or any(token.value in {"(", ")", ",", "->"} for token in declaration):
        return None
    names = [pos for pos, token in enumerate(declaration) if token.kind == "identifier"]
    if len(names) < 2:
        return None
    name_index = names[-1]
    if name_index != len(declaration) - 1:
        return None
    type_tokens = declaration[:name_index]
    type_name = "".join(token.value for token in type_tokens)
    if not type_name or type_tokens[0].kind != "identifier":
        return None
    name = declaration[name_index]
    result: dict[str, object] = {"name": name.value, "type": type_name, "line": name.line}
    if any(item.name in {"Id", "EmbeddedId"} for item in annotations):
        result["primaryKey"] = True
    return result, annotations, type_tokens


def _entity_fields(tokens: list[Token]) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    fields: list[dict[str, object]] = []
    relationships: list[dict[str, object]] = []
    for segment in _member_segments(tokens):
        parsed = _field(segment)
        if parsed is None:
            continue
        field, annotations, type_tokens = parsed
        fields.append(field)
        for annotation in annotations:
            if annotation.name not in _RELATIONSHIPS:
                continue
            target = _target_entity(annotation.arguments) or _type_target(type_tokens, annotation.name)
            if target is not None:
                relationships.append({
                    "field": field["name"], "target": target,
                    "kind": annotation.name, "line": field["line"],
                })
    return fields, relationships


def _repository(header: list[Token], name: str, line: int) -> dict[str, object] | None:
    extends = next((index for index, token in enumerate(header) if token.value == "extends"), None)
    if extends is None:
        return None
    matches: list[tuple[str, str]] = []
    for index in range(extends + 1, len(header) - 1):
        token = header[index]
        if token.value not in _REPOSITORY_TYPES or header[index + 1].value != "<":
            continue
        closing = _match(header, index + 1, "<", ">")
        if closing is None:
            continue
        parameters = header[index + 2:closing]
        comma = next((pos for pos, item in enumerate(parameters) if item.value == ","), None)
        if comma is None:
            continue
        entity = _qualified_identifier(parameters[:comma])
        if entity:
            matches.append((token.value, entity))
    if len(matches) != 1:
        return None
    kind, entity = matches[0]
    return {"name": name, "line": line, "entity": entity, "kind": kind}


def crawl_jpa_source(relative_path: str, source: bytes | str) -> dict[str, list[dict[str, object]]]:
    """Read field-based JPA entity and Spring Data repository declarations."""
    tokens = tokenize(source)
    entities: list[dict[str, object]] = []
    repositories: list[dict[str, object]] = []
    pending: list[_Annotation] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.value == "@":
            parsed = _annotation(tokens, index)
            if parsed is not None:
                annotation, index = parsed
                pending.append(annotation)
                continue
        if token.value in _MODIFIERS:
            index += 1
            continue
        if token.value in {"class", "interface"} and index + 1 < len(tokens) and tokens[index + 1].kind == "identifier":
            name = tokens[index + 1].value
            opening = next((pos for pos in range(index + 2, len(tokens))
                            if tokens[pos].value in {"{", ";"}), None)
            if opening is None or tokens[opening].value != "{":
                pending.clear()
                index += 1
                continue
            closing = _match(tokens, opening, "{", "}")
            if closing is None:
                pending.clear()
                index += 1
                continue
            header = tokens[index + 2:opening]
            if token.value == "class" and any(item.name == "Entity" for item in pending):
                fields, relationships = _entity_fields(tokens[opening + 1:closing])
                entities.append({
                    "name": name, "line": token.line,
                    "fields": fields, "relationships": relationships,
                })
            elif token.value == "interface":
                repository = _repository(header, name, token.line)
                if repository:
                    repositories.append(repository)
            pending.clear()
            index = closing + 1
            continue
        pending.clear()
        index += 1
    return {"entities": entities, "repositories": repositories, "warnings": []}
