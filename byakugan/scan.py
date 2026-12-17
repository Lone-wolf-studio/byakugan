"""Static, dependency-free discovery for the first Byakugan CLI layer."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator, Mapping
from pathlib import Path

from .project_map import ProjectMap
from .java.shared.declarations_crawler import crawl_java_source
from .java.frameworks.springboot.routes_crawler import crawl_springboot_source
from .java.frameworks.jpa.entities_crawler import crawl_jpa_source
from .java.project_map import add_java_to_map
from .javascript.project_map import add_javascript_imports_to_map
from .javascript.shared.imports_crawler import extract_imports
from .javascript.typescript.tsconfig_crawler import local_extends_paths, parse_tsconfig
from .javascript.node.express.routes_crawler import crawl_express_source
from .javascript.node.package_crawler import crawl_node_package
from .javascript.node.project_map import add_express_to_map, add_node_packages_to_map
from .javascript.react.react_crawler import extract_react
from .javascript.react.project_map import add_react_to_map
from .python.project_map import add_python_web_routes_to_map
from .python.django import analyze_django
from .python.django.model_usage import add_django_view_model_connections
from .python.django.project_map import add_django_to_map
from .python.django.views_crawler import link_django_views
from .python.fastapi import extract_fastapi_routes
from .python.fastapi.routers_crawler import add_fastapi_router_connections
from .python.flask import extract_flask_routes
from .python.flask.blueprints_crawler import add_flask_blueprint_connections


_LANGUAGES = {
    ".py": "Python",
    ".java": "Java",
    ".go": "Go",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
}
_SKIP_DIRECTORIES = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules",
    "vendor", "dist", "build", "target", "coverage", "__pycache__",
    ".next", ".nuxt", ".turbo", ".cache", ".idea", ".gradle", "out",
}
_MAX_FILE_BYTES = 512 * 1024
_MAX_SOURCE_FILES = 10_000


def _relative(root: Path, file: Path) -> str:
    return file.relative_to(root).as_posix()


def _discover(root: Path, warnings: list[str]) -> list[Path]:
    """Find regular files without following links into another directory."""
    found: list[Path] = []

    def visit(directory: Path) -> None:
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda item: (item.name.casefold(), item.name))
        except OSError as error:
            warnings.append(f"Cannot list {_relative(root, directory) or '.'}: {type(error).__name__}")
            return

        for entry in entries:
            child = Path(entry.path)
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in _SKIP_DIRECTORIES:
                        visit(child)
                elif entry.is_file(follow_symlinks=False):
                    found.append(child)
            except OSError as error:
                warnings.append(f"Cannot inspect {_relative(root, child)}: {type(error).__name__}")

    visit(root)
    return sorted(found, key=lambda file: (_relative(root, file).casefold(), _relative(root, file)))


def _read_small(root: Path, file: Path, warnings: list[str]) -> bytes | None:
    relative = _relative(root, file)
    try:
        with file.open("rb") as stream:
            content = stream.read(_MAX_FILE_BYTES + 1)
    except OSError as error:
        warnings.append(f"Cannot read {relative}: {type(error).__name__}")
        return None
    if len(content) > _MAX_FILE_BYTES:
        warnings.append(f"Skipped {relative}: larger than {_MAX_FILE_BYTES} bytes")
        return None
    if b"\0" in content:
        warnings.append(f"Skipped {relative}: binary content")
        return None
    return content


class _LazyPythonSources(Mapping[str, bytes]):
    """Expose scanned Python files without keeping their contents in memory."""

    def __init__(self, root: Path, paths: dict[str, Path], warnings: list[str]) -> None:
        self._root = root
        self._paths = paths
        self._warnings = warnings

    def __getitem__(self, relative: str) -> bytes:
        file = self._paths[relative]
        source = _read_small(self._root, file, self._warnings)
        if source is None:
            raise KeyError(relative)
        return source

    def __iter__(self) -> Iterator[str]:
        return iter(self._paths)

    def __len__(self) -> int:
        return len(self._paths)


def _frameworks(
    root: Path,
    paths: list[Path],
    warnings: list[str],
    files: list[dict[str, object]],
) -> list[dict[str, object]]:
    found: dict[str, set[str]] = {}

    def add(name: str, evidence: str) -> None:
        found.setdefault(name, set()).add(evidence)

    for file in paths:
        name = file.name
        if name not in {
            "package.json", "requirements.txt", "pyproject.toml", "Pipfile",
            "pom.xml", "build.gradle", "build.gradle.kts", "go.mod",
        }:
            continue
        relative = _relative(root, file)
        raw = _read_small(root, file, warnings)
        if raw is None:
            continue
        content = raw.decode("utf-8", errors="replace")

        if name == "package.json":
            try:
                manifest = json.loads(content)
                if not isinstance(manifest, dict):
                    raise ValueError("Expected a JSON object")
            except (json.JSONDecodeError, ValueError):
                warnings.append(f"Cannot parse {relative} as package.json")
                continue
            dependencies: dict[str, object] = {}
            for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                value = manifest.get(section)
                if isinstance(value, dict):
                    dependencies.update(value)
            for package, framework in (
                ("react", "React"), ("next", "Next.js"),
                ("express", "Express"), ("@nestjs/core", "NestJS"),
                ("vue", "Vue"), ("@angular/core", "Angular"),
            ):
                if package in dependencies:
                    add(framework, f"{relative}: {package}")
        elif name in {"requirements.txt", "pyproject.toml", "Pipfile"}:
            # These formats differ. Dependency names are enough for a first inventory.
            for package, framework in (("django", "Django"), ("fastapi", "FastAPI"), ("flask", "Flask")):
                if re.search(rf"\b{package}\b", content, flags=re.IGNORECASE):
                    add(framework, relative)
        elif name in {"pom.xml", "build.gradle", "build.gradle.kts"}:
            if "spring-boot" in content.lower():
                add("Spring Boot", relative)
        elif name == "go.mod" and "github.com/gin-gonic/gin" in content:
            add("Gin", relative)

    basenames = {file.name for file in paths}
    if "manage.py" in basenames and "settings.py" in basenames:
        add("Django", "manage.py + settings.py")
    for file in files:
        if file.get("models"):
            add("Django", f"{file['path']}: model declarations")
        if file.get("entities") or file.get("repositories"):
            add("JPA", f"{file['path']}: persistence declarations")
        for route in file.get("routes", []):
            framework = route.get("framework", "Django")
            if framework == "Django":
                add("Django", f"{file['path']}: URL patterns")
            elif framework in {"Flask", "FastAPI"}:
                add(framework, f"{file['path']}: route declarations")
            elif framework == "Express":
                add("Express", f"{file['path']}: route declarations")
            elif framework == "React Router":
                add("React Router", f"{file['path']}: route declarations")
            elif framework == "Spring Boot":
                add("Spring Boot", f"{file['path']}: route declarations")
    return [
        {"name": name, "evidence": sorted(evidence)}
        for name, evidence in sorted(found.items())
    ]


def scan_project(directory: str | Path) -> dict[str, object]:
    """Return a deterministic map of recognized source files and frameworks.

    Project code is read as data. Nothing in the target project is imported,
    executed, installed, or built.
    """
    root = Path(directory).resolve()
    if not root.exists():
        raise ValueError(f"Directory does not exist: {directory}")
    if not root.is_dir():
        raise ValueError(f"Not a directory: {directory}")

    warnings: list[str] = []
    paths = _discover(root, warnings)
    sources = [file for file in paths if file.suffix.lower() in _LANGUAGES]
    if len(sources) > _MAX_SOURCE_FILES:
        warnings.append(
            f"Source file limit reached: scanning first {_MAX_SOURCE_FILES} of {len(sources)}"
        )

    files: list[dict[str, object]] = []
    python_paths: dict[str, Path] = {}
    counts: dict[str, int] = {}
    model_count = 0
    route_count = 0
    import_count = 0
    java_type_count = 0
    entity_count = 0
    repository_count = 0
    for file in sources[:_MAX_SOURCE_FILES]:
        source = _read_small(root, file, warnings)
        if source is None:
            continue
        language = _LANGUAGES[file.suffix.lower()]
        relative = _relative(root, file)
        entry: dict[str, object] = {"path": relative, "language": language}
        if language == "Python":
            python_paths[relative] = file
            findings = analyze_django(relative, source)
            warnings.extend(findings["warnings"])
            if findings["models"]:
                entry["models"] = findings["models"]
                model_count += len(findings["models"])
            if findings["routes"]:
                entry["routes"] = findings["routes"]
                route_count += len(findings["routes"])
            flask_findings = extract_flask_routes(relative, source)
            warnings.extend(flask_findings["warnings"])
            if flask_findings["routes"]:
                entry.setdefault("routes", []).extend(flask_findings["routes"])
                route_count += len(flask_findings["routes"])
            fastapi_findings = extract_fastapi_routes(relative, source)
            warnings.extend(fastapi_findings["warnings"])
            if fastapi_findings["routes"]:
                entry.setdefault("routes", []).extend(fastapi_findings["routes"])
                route_count += len(fastapi_findings["routes"])
        elif language == "Java":
            java = crawl_java_source(relative, source)
            warnings.extend(java["warnings"])
            entry["java"] = {
                "package": java["package"],
                "imports": java["imports"],
                "types": java["types"],
            }
            java_type_count += len(java["types"])
            spring = crawl_springboot_source(relative, source)
            warnings.extend(spring["warnings"])
            if spring["controllers"]:
                entry["spring"] = {"controllers": spring["controllers"]}
            if spring["routes"]:
                entry["routes"] = spring["routes"]
                route_count += len(spring["routes"])
            jpa = crawl_jpa_source(relative, source)
            warnings.extend(jpa["warnings"])
            if jpa["entities"]:
                entry["entities"] = jpa["entities"]
                entity_count += len(jpa["entities"])
            if jpa["repositories"]:
                entry["repositories"] = jpa["repositories"]
                repository_count += len(jpa["repositories"])
        elif language in {"JavaScript", "TypeScript"}:
            imports = extract_imports(relative, source)
            if imports:
                entry["imports"] = imports
                import_count += len(imports)
            express = crawl_express_source(relative, source)
            warnings.extend(express["warnings"])
            if express["routes"]:
                entry["routes"] = express["routes"]
                route_count += len(express["routes"])
            if express["owners"] or express["mounts"] or express["exports"]:
                entry["express"] = {
                    "owners": express["owners"],
                    "mounts": express["mounts"],
                    "exports": express["exports"],
                }
            react = extract_react(relative, source)
            if react["routes"]:
                entry.setdefault("routes", []).extend(react["routes"])
                route_count += len(react["routes"])
            if react["components"] or react["exports"]:
                entry["react"] = {
                    "components": react["components"],
                    "exports": react["exports"],
                }
        files.append(entry)
        counts[language] = counts.get(language, 0) + 1

    json_paths = {
        _relative(root, file): file for file in paths
        if file.suffix.lower() == ".json"
    }
    available_json = set(json_paths)
    pending_configs = [
        relative for relative, file in json_paths.items()
        if file.name in {"tsconfig.json", "jsconfig.json"}
    ]
    seen_configs: set[str] = set()
    tsconfigs = []
    for relative in pending_configs:
        if relative in seen_configs:
            continue
        seen_configs.add(relative)
        source = _read_small(root, json_paths[relative], warnings)
        if source is None:
            continue
        try:
            config = parse_tsconfig(relative, source)
        except ValueError as error:
            warnings.append(str(error))
            continue
        tsconfigs.append(config)
        pending_configs.extend(local_extends_paths(config, available_json))

    packages = []
    for file in paths:
        if file.name != "package.json":
            continue
        source = _read_small(root, file, warnings)
        if source is None:
            continue
        relative = _relative(root, file)
        package = crawl_node_package(relative, source)
        warnings.extend(package.pop("warnings"))
        packages.append({"path": relative, **package})

    python_sources = _LazyPythonSources(root, python_paths, warnings)
    django_files = [
        {**file, "routes": [
            route for route in file.get("routes", [])
            if route.get("framework", "Django") == "Django"
        ]}
        for file in files
    ]
    resolved_views = link_django_views(django_files, python_sources)
    resolved_views += sum(
        1 for file in files for route in file.get("routes", [])
        if route.get("framework") in {"Flask", "FastAPI", "Spring Boot"} and "view" in route
    )
    project_map = ProjectMap()
    for file in files:
        path = file["path"]
        project_map.add_node(f"file:{path}", "file", path, path, language=file["language"])
    java_connections = add_java_to_map(project_map, files)
    resolved_imports = add_javascript_imports_to_map(project_map, files, tsconfigs)
    add_node_packages_to_map(project_map, packages, files)
    resolved_views += add_express_to_map(project_map, files, tsconfigs)
    resolved_views += add_react_to_map(project_map, files, tsconfigs)
    add_django_to_map(project_map, files)
    add_python_web_routes_to_map(project_map, files)
    add_flask_blueprint_connections(project_map, files, python_sources)
    add_fastapi_router_connections(project_map, files, python_sources)
    add_django_view_model_connections(project_map, files, python_sources)
    return {
        "schemaVersion": 1,
        "project": {"name": root.name},
        "summary": {
            "sourceFiles": len(files),
            "languages": dict(sorted(counts.items())),
            "frameworks": _frameworks(root, paths, warnings, files),
            "models": model_count,
            "routes": route_count,
            "resolvedViews": resolved_views,
            "imports": import_count,
            "resolvedImports": resolved_imports,
            "javaTypes": java_type_count,
            "entities": entity_count,
            "repositories": repository_count,
            **java_connections,
            "packages": len(packages),
        },
        "files": files,
        "packages": packages,
        "projectMap": project_map.as_dict(),
        "warnings": sorted(set(warnings)),
    }
