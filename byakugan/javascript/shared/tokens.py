"""Small, dependency-free JavaScript token stream for static crawlers.

This is a lexer, not a JavaScript parser. It deliberately keeps template literals
and malformed strings separate from ordinary string literals so callers cannot
mistake a computed value for a static path.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    line: int


_ESCAPES = {
    "0": "\0",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "/": "/",
}
_REGEX_PREFIXES = {
    "(", "[", "{", "=", ":", ",", ";", "!", "?", "&", "|", "=>",
}
_REGEX_WORD_PREFIXES = {
    "return", "throw", "case", "delete", "void", "typeof", "instanceof",
    "in", "of", "yield", "await",
}


def _quoted(source: str, start: int) -> tuple[int, str | None]:
    """Return the position after a quote and its value, or None if uncertain."""
    quote = source[start]
    chars: list[str] = []
    index = start + 1
    while index < len(source):
        char = source[index]
        if char == quote:
            return index + 1, "".join(chars)
        if char in "\r\n":
            return index, None
        if char != "\\":
            chars.append(char)
            index += 1
            continue
        if index + 1 >= len(source):
            return len(source), None
        escape = source[index + 1]
        if escape in "\r\n":
            index += 2
            if escape == "\r" and index < len(source) and source[index] == "\n":
                index += 1
            continue
        if escape in _ESCAPES:
            chars.append(_ESCAPES[escape])
            index += 2
            continue
        if escape in {"x", "u"}:
            width = 2 if escape == "x" else 4
            digits = source[index + 2:index + 2 + width]
            if len(digits) == width and all(char in "0123456789abcdefABCDEF" for char in digits):
                chars.append(chr(int(digits, 16)))
                index += 2 + width
                continue
        # Unknown escapes have context-dependent meaning in JavaScript. Do not
        # report the literal as a definite static path.
        index += 2
        while index < len(source) and source[index] != quote and source[index] not in "\r\n":
            if source[index] == "\\":
                index += 2
            else:
                index += 1
        return min(index + 1, len(source)) if index < len(source) and source[index] == quote else index, None
    return index, None


def _line_comment(source: str, start: int) -> int:
    end = source.find("\n", start)
    return len(source) if end < 0 else end


def _block_comment(source: str, start: int) -> int:
    end = source.find("*/", start + 2)
    return len(source) if end < 0 else end + 2


def _template(source: str, start: int) -> int:
    """Skip a whole template, including balanced interpolation expressions."""
    index = start + 1
    while index < len(source):
        char = source[index]
        if char == "\\":
            index += 2
        elif char == "`":
            return index + 1
        elif source.startswith("${", index):
            index = _template_expression(source, index + 2)
        else:
            index += 1
    return len(source)


def _template_expression(source: str, start: int) -> int:
    depth = 1
    index = start
    while index < len(source):
        char = source[index]
        if char in "\"'":
            index, _ = _quoted(source, index)
        elif char == "`":
            index = _template(source, index)
        elif source.startswith("//", index):
            index = _line_comment(source, index)
        elif source.startswith("/*", index):
            index = _block_comment(source, index)
        elif char == "/":
            regex_end = _regex(source, index)
            index = regex_end if regex_end is not None else index + 1
        elif char == "{":
            depth += 1
            index += 1
        elif char == "}":
            depth -= 1
            index += 1
            if depth == 0:
                return index
        else:
            index += 1
    return len(source)


def _regex(source: str, start: int) -> int | None:
    """Find a regex terminator without mistaking escapes or classes for it."""
    index = start + 1
    in_class = False
    while index < len(source) and source[index] not in "\r\n":
        char = source[index]
        if char == "\\":
            index += 2
        elif char == "[":
            in_class = True
            index += 1
        elif char == "]":
            in_class = False
            index += 1
        elif char == "/" and not in_class:
            index += 1
            while index < len(source) and (source[index].isalpha() or source[index].isdigit()):
                index += 1
            return index
        else:
            index += 1
    return None


def _starts_regex(previous: Token | None) -> bool:
    return (
        previous is None
        or previous.kind == "punct" and previous.value in _REGEX_PREFIXES
        or previous.kind == "identifier" and previous.value in _REGEX_WORD_PREFIXES
    )


def tokenize(source: bytes | str) -> list[Token]:
    """Return lexical tokens with 1-based line numbers, without executing code."""
    if isinstance(source, bytes):
        source = source.decode("utf-8", errors="replace")
    tokens: list[Token] = []
    index = 0
    line = 1
    while index < len(source):
        char = source[index]
        start = index
        start_line = line
        if char.isspace():
            index += 1
        elif source.startswith("//", index):
            index = _line_comment(source, index)
        elif source.startswith("/*", index):
            index = _block_comment(source, index)
        elif char in "\"'":
            index, value = _quoted(source, index)
            tokens.append(Token("string" if value is not None else "invalid", value or "", start_line))
        elif char == "`":
            index = _template(source, index)
            tokens.append(Token("template", source[start + 1:index - 1], start_line))
        elif char == "/" and _starts_regex(tokens[-1] if tokens else None):
            regex_end = _regex(source, index)
            if regex_end is None:
                tokens.append(Token("punct", char, start_line))
                index += 1
            else:
                index = regex_end
        elif char.isalpha() or char in "_$":
            index += 1
            while index < len(source) and (source[index].isalnum() or source[index] in "_$"):
                index += 1
            tokens.append(Token("identifier", source[start:index], start_line))
        elif char.isdigit():
            index += 1
            while index < len(source) and (source[index].isalnum() or source[index] in "._"):
                index += 1
            tokens.append(Token("number", source[start:index], start_line))
        else:
            if source.startswith("...", index):
                index += 3
            elif source.startswith("=>", index):
                index += 2
            else:
                index += 1
            tokens.append(Token("punct", source[start:index], start_line))
        line += source[start:index].count("\n")
    return tokens
