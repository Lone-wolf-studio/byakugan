"""A small Java token stream for static, dependency-free crawlers.

This is intentionally a lexer rather than a full Java parser. Comments and
character literals cannot masquerade as annotations or import declarations.
Only safely decoded ordinary string literals are marked as static strings.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    line: int


_ESCAPES = {
    "b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r",
    '"': '"', "'": "'", "\\": "\\", "s": " ",
}


def _quoted(source: str, start: int) -> tuple[int, str | None]:
    """Read an ordinary Java string or character literal."""
    quote = source[start]
    chars: list[str] = []
    valid = True
    index = start + 1
    while index < len(source):
        char = source[index]
        if char == quote:
            return index + 1, "".join(chars) if valid else None
        if char == "\n":
            return index, None
        if char != "\\":
            chars.append(char)
            index += 1
            continue
        if index + 1 >= len(source):
            return len(source), None
        escaped = source[index + 1]
        if escaped in _ESCAPES:
            chars.append(_ESCAPES[escaped])
            index += 2
        elif escaped in "01234567":
            # Java octal escapes have at most three digits, and a three-digit
            # escape may start only with 0 through 3.
            maximum = 3 if escaped in "0123" else 2
            digits = escaped
            cursor = index + 2
            while len(digits) < maximum and cursor < len(source) and source[cursor] in "01234567":
                digits += source[cursor]
                cursor += 1
            chars.append(chr(int(digits, 8)))
            index = cursor
        else:
            # Unicode escapes are processed before Java lexical analysis and
            # unknown escapes need compiler context. Keep the token opaque.
            valid = False
            index += 2
    return index, None


def _text_block(source: str, start: int) -> int:
    index = start + 3
    while index < len(source):
        if source[index] == "\\":
            index += 2
        elif source.startswith('"""', index):
            return index + 3
        else:
            index += 1
    return len(source)


def tokenize(source: bytes | str) -> list[Token]:
    """Return Java tokens with 1-based lines, without interpreting code."""
    if isinstance(source, bytes):
        source = source.decode("utf-8", errors="replace")
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    tokens: list[Token] = []
    index = 0
    line = 1
    while index < len(source):
        start = index
        start_line = line
        char = source[index]
        if char.isspace():
            index += 1
        elif source.startswith("//", index):
            end = source.find("\n", index + 2)
            index = len(source) if end < 0 else end
        elif source.startswith("/*", index):
            end = source.find("*/", index + 2)
            index = len(source) if end < 0 else end + 2
        elif source.startswith('"""', index):
            index = _text_block(source, index)
            tokens.append(Token("text-block", "", start_line))
        elif char in {'"', "'"}:
            index, value = _quoted(source, index)
            kind = ("string" if char == '"' else "char") if value is not None else "invalid"
            tokens.append(Token(kind, value if value is not None else "", start_line))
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
            for punctuation in ("...", "::", "->"):
                if source.startswith(punctuation, index):
                    index += len(punctuation)
                    break
            else:
                index += 1
            tokens.append(Token("punct", source[start:index], start_line))
        line += source[start:index].count("\n")
    return tokens
