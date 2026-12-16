"""Resolve only unambiguous local JavaScript and TypeScript source files."""

from __future__ import annotations

import posixpath
from collections.abc import Collection


SOURCE_SUFFIXES = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
_TYPESCRIPT_OUTPUTS = {
    ".js": (".ts", ".tsx"),
    ".jsx": (".tsx",),
    ".mjs": (".mts",),
    ".cjs": (".cts",),
}


def _safe_stem(stem: str) -> str | None:
    if not stem or "\\" in stem or "?" in stem or "#" in stem:
        return None
    normalized = posixpath.normpath(stem)
    if normalized in {"", ".", ".."} or normalized.startswith(("../", "/")):
        return None
    return normalized


def resolve_source_stem(stem: str, known_paths: Collection[str]) -> str | None:
    """Resolve a project-root-relative source stem, returning one definite file.

    An explicitly written source extension wins over TypeScript's corresponding
    output extension. An extensionless stem must match exactly one source file
    or index file; ambiguous matches are intentionally left unresolved.
    """
    stem = _safe_stem(stem)
    if stem is None:
        return None
    suffix = posixpath.splitext(stem)[1].lower()
    if suffix:
        if suffix not in SOURCE_SUFFIXES:
            return None
        if stem in known_paths:
            return stem
        substitutes = [stem[:-len(suffix)] + extension for extension in _TYPESCRIPT_OUTPUTS.get(suffix, ())]
        matches = [candidate for candidate in substitutes if candidate in known_paths]
        return matches[0] if len(matches) == 1 else None

    candidates = [stem + suffix for suffix in SOURCE_SUFFIXES]
    candidates.extend(posixpath.join(stem, "index" + suffix) for suffix in SOURCE_SUFFIXES)
    matches = [candidate for candidate in candidates if candidate in known_paths]
    return matches[0] if len(matches) == 1 else None


def resolve_local_module(
    importer: str,
    specifier: str,
    known_paths: Collection[str],
) -> str | None:
    """Resolve a relative specifier against a known project file inventory."""
    if not specifier.startswith(("./", "../")):
        return None
    if _safe_stem(importer) is None:
        return None
    stem = posixpath.join(posixpath.dirname(importer), specifier)
    return resolve_source_stem(stem, known_paths)
