"""Resolve local TypeScript path aliases from static tsconfig data."""

from __future__ import annotations

import json
import posixpath
from collections.abc import Collection
from dataclasses import dataclass

from ..shared.module_resolver import resolve_source_stem


@dataclass(frozen=True)
class TSConfig:
    path: str
    base_url: str
    aliases: tuple[tuple[str, tuple[str, ...]], ...]
    extends: tuple[str, ...] = ()
    base_url_explicit: bool = False
    paths_explicit: bool = False


@dataclass(frozen=True)
class _EffectiveConfig:
    base_url: str | None = None
    aliases: tuple[tuple[str, tuple[str, ...]], ...] = ()
    alias_base: str = ""
    has_paths: bool = False


def _jsonc_without_comments(source: str) -> str:
    """Replace JSONC comments with spaces while preserving string contents."""
    result: list[str] = []
    index = 0
    quoted = False
    escaped = False
    while index < len(source):
        char = source[index]
        next_char = source[index + 1] if index + 1 < len(source) else ""
        if quoted:
            result.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            index += 1
        elif char == '"':
            quoted = True
            result.append(char)
            index += 1
        elif char == "/" and next_char == "/":
            result.extend((" ", " "))
            index += 2
            while index < len(source) and source[index] not in "\r\n":
                result.append(" ")
                index += 1
        elif char == "/" and next_char == "*":
            result.extend((" ", " "))
            index += 2
            while index < len(source):
                if source[index:index + 2] == "*/":
                    result.extend((" ", " "))
                    index += 2
                    break
                result.append(source[index] if source[index] in "\r\n" else " ")
                index += 1
        else:
            result.append(char)
            index += 1
    return "".join(result)


def _jsonc_without_trailing_commas(source: str) -> str:
    result = list(source)
    quoted = False
    escaped = False
    for index, char in enumerate(source):
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == ",":
            next_index = index + 1
            while next_index < len(source) and source[next_index].isspace():
                next_index += 1
            if next_index < len(source) and source[next_index] in "}]":
                result[index] = " "
    return "".join(result)


def _root_relative(path: str) -> str | None:
    if path.startswith("/") or ":" in path or "\\" in path:
        return None
    normalized = posixpath.normpath(path)
    if normalized == ".." or normalized.startswith("../"):
        return None
    return "" if normalized == "." else normalized


def parse_tsconfig(path: str, source: bytes) -> TSConfig:
    """Read local paths/baseUrl/extends settings; malformed JSONC raises ValueError."""
    try:
        text = source.decode("utf-8-sig")
        document = json.loads(
            _jsonc_without_trailing_commas(_jsonc_without_comments(text))
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot parse {path} as tsconfig") from error
    if not isinstance(document, dict):
        raise ValueError(f"Cannot parse {path} as tsconfig")
    options = document.get("compilerOptions", {})
    if not isinstance(options, dict):
        raise ValueError(f"Cannot parse {path} as tsconfig")
    raw_extends = document.get("extends", [])
    if isinstance(raw_extends, str):
        extends = (raw_extends,)
    elif isinstance(raw_extends, list) and all(isinstance(item, str) for item in raw_extends):
        extends = tuple(raw_extends)
    else:
        raise ValueError(f"Cannot parse {path} as tsconfig")
    config_dir = posixpath.dirname(path)
    raw_base = options.get("baseUrl", ".")
    if not isinstance(raw_base, str):
        raise ValueError(f"Cannot parse {path} as tsconfig")
    base_url = _root_relative(posixpath.join(config_dir, raw_base))
    if base_url is None:
        raise ValueError(f"Cannot parse {path} as tsconfig")

    aliases: list[tuple[str, tuple[str, ...]]] = []
    raw_paths = options.get("paths", {})
    if isinstance(raw_paths, dict):
        for pattern, targets in raw_paths.items():
            if (
                not isinstance(pattern, str)
                or pattern.count("*") > 1
                or not isinstance(targets, list)
            ):
                continue
            valid_targets = tuple(
                target for target in targets
                if isinstance(target, str) and target.count("*") <= 1
            )
            if valid_targets:
                aliases.append((pattern, valid_targets))
    return TSConfig(
        path, base_url, tuple(sorted(aliases)), extends,
        "baseUrl" in options, "paths" in options,
    )


def _extended_path(config: TSConfig, reference: str, available_paths: Collection[str]) -> str | None:
    """Resolve only unambiguous, project-local extends references."""
    if not (reference.startswith(("./", "../")) or reference in {".", ".."}):
        return None
    if "\\" in reference or ":" in reference:
        return None
    base = _root_relative(posixpath.join(posixpath.dirname(config.path), reference))
    if base is None:
        return None
    candidates = (base,) if base.endswith(".json") else (
        base + ".json", posixpath.join(base, "tsconfig.json")
    )
    present = [candidate for candidate in candidates if candidate in available_paths]
    return present[0] if len(present) == 1 else None


def local_extends_paths(config: TSConfig, available_paths: set[str]) -> list[str]:
    """List only definite project-local config files named by ``extends``."""
    paths: list[str] = []
    for reference in config.extends:
        path = _extended_path(config, reference, available_paths)
        if path is not None and path not in paths:
            paths.append(path)
    return paths


def _effective(
    config: TSConfig, configs: dict[str, TSConfig], stack: frozenset[str] = frozenset(),
) -> _EffectiveConfig | None:
    if config.path in stack or len(stack) >= 64:
        return None
    stack = stack | {config.path}
    base_url: str | None = None
    aliases: tuple[tuple[str, tuple[str, ...]], ...] = ()
    alias_base = ""
    has_paths = False
    for reference in config.extends:
        parent_path = _extended_path(config, reference, configs)
        if parent_path is None:
            # A local mapping remains definite if both of its inputs override
            # anything that an unavailable package config might supply.
            if config.paths_explicit and config.base_url_explicit:
                continue
            return None
        parent = _effective(configs[parent_path], configs, stack)
        if parent is None:
            return None
        if parent.base_url is not None:
            base_url = parent.base_url
        if parent.has_paths:
            aliases = parent.aliases
            alias_base = parent.alias_base
            has_paths = True
    if config.base_url_explicit:
        base_url = config.base_url
    if config.paths_explicit:
        aliases = config.aliases
        alias_base = base_url if base_url is not None else posixpath.dirname(config.path)
        has_paths = True
    return _EffectiveConfig(base_url, aliases, alias_base, has_paths)


def _capture(pattern: str, specifier: str) -> str | None:
    if "*" not in pattern:
        return "" if pattern == specifier else None
    prefix, suffix = pattern.split("*", 1)
    if not specifier.startswith(prefix) or not specifier.endswith(suffix):
        return None
    if len(specifier) < len(prefix) + len(suffix):
        return None
    return specifier[len(prefix):len(specifier) - len(suffix) if suffix else None]


def resolve_tsconfig_alias(
    importer: str,
    specifier: str,
    known_paths: set[str],
    configs: list[TSConfig],
) -> str | None:
    """Resolve only one source target under the nearest applicable tsconfig."""
    if specifier.startswith((".", "/")):
        return None
    applicable = [
        config for config in configs
        if posixpath.basename(config.path) in {"tsconfig.json", "jsconfig.json"}
        if not posixpath.dirname(config.path)
        or importer.startswith(posixpath.dirname(config.path) + "/")
    ]
    if importer.endswith((".ts", ".tsx", ".mts", ".cts")):
        applicable = [
            config for config in applicable
            if posixpath.basename(config.path) == "tsconfig.json"
        ]
    else:
        jsconfigs = [
            config for config in applicable
            if posixpath.basename(config.path) == "jsconfig.json"
        ]
        if jsconfigs:
            applicable = jsconfigs
    if not applicable:
        return None
    config = max(applicable, key=lambda item: len(posixpath.dirname(item.path)))
    by_path = {item.path: item for item in configs}
    effective = _effective(config, by_path)
    if effective is None:
        return None
    matches = [
        (pattern, targets, capture)
        for pattern, targets in effective.aliases
        if (capture := _capture(pattern, specifier)) is not None
    ]
    exact = [match for match in matches if "*" not in match[0]]
    if exact:
        matches = exact
    destinations: set[str] = set()
    for _, targets, capture in matches:
        for target in targets:
            candidate = _root_relative(
                posixpath.join(effective.alias_base, target.replace("*", capture))
            )
            if candidate is None:
                continue
            resolved = resolve_source_stem(candidate, known_paths)
            if resolved:
                destinations.add(resolved)
    if not matches and effective.base_url is not None:
        candidate = _root_relative(posixpath.join(effective.base_url, specifier))
        if candidate is not None:
            resolved = resolve_source_stem(candidate, known_paths)
            if resolved:
                destinations.add(resolved)
    return next(iter(destinations)) if len(destinations) == 1 else None
