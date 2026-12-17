"""Command-line entry point for a static project inventory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .scan import scan_project


def render_text(report: dict) -> str:
    """Render a compact report; JSON contains the complete inventory."""
    summary = report["summary"]
    languages = ", ".join(
        f"{name} {count}" for name, count in summary["languages"].items()
    ) or "none"
    frameworks = "; ".join(
        f"{item['name']} ({', '.join(item['evidence'])})"
        for item in summary["frameworks"]
    ) or "none detected"
    lines = [
        f"Byakugan: {report['project']['name']}",
        "Static project inventory (best effort)",
        "",
        f"Source files: {summary['sourceFiles']}",
        f"Languages: {languages}",
        f"Frameworks: {frameworks}",
        f"Resolved views: {summary.get('resolvedViews', 0)}",
        f"Module references: {summary.get('imports', 0)} ({summary.get('resolvedImports', 0)} local links)",
        f"Node packages: {summary.get('packages', 0)}",
    ]
    if summary.get("javaTypes"):
        lines.append(f"Java types: {summary['javaTypes']}")
    if summary.get("entities") or summary.get("repositories"):
        lines.append(
            f"JPA: {summary.get('entities', 0)} entities, {summary.get('repositories', 0)} repositories"
        )
    models = [
        (file["path"], model)
        for file in report["files"]
        for model in file.get("models", [])
    ]
    routes = [
        (file["path"], route)
        for file in report["files"]
        for route in file.get("routes", [])
    ]
    lines.extend(["", f"Models ({len(models)}):"])
    for file_path, model in models[:30]:
        lines.append(f"  {model['name']}  {file_path}:{model['line']}")
        for field in model["fields"]:
            lines.append(f"    {field['name']}: {field['type']}")
        for relationship in model["relationships"]:
            lines.append(f"    {relationship['field']} → {relationship['target']}")
    if len(models) > 30:
        lines.append(f"  … {len(models) - 30} more in JSON output")
    java_types = [
        (file["path"], file["java"]["package"], item)
        for file in report["files"] if isinstance(file.get("java"), dict)
        for item in file["java"].get("types", [])
    ]
    if java_types:
        lines.extend(["", f"Java types ({len(java_types)}):"])
        for file_path, package, item in java_types[:30]:
            qualified = f"{package}.{item['name']}" if package else item["name"]
            lines.append(f"  {item['kind']} {qualified}  {file_path}:{item['line']}")
        if len(java_types) > 30:
            lines.append(f"  … {len(java_types) - 30} more in JSON output")
    entities = [
        (file["path"], entity)
        for file in report["files"] for entity in file.get("entities", [])
    ]
    if entities:
        lines.extend(["", f"JPA entities ({len(entities)}):"])
        for file_path, entity in entities[:30]:
            lines.append(f"  {entity['name']}  {file_path}:{entity['line']}")
            for field in entity.get("fields", []):
                marker = " [id]" if field.get("primaryKey") else ""
                lines.append(f"    {field['name']}: {field['type']}{marker}")
            for relation in entity.get("relationships", []):
                lines.append(
                    f"    {relation['field']} → {relation['target']} ({relation['kind']})"
                )
        if len(entities) > 30:
            lines.append(f"  … {len(entities) - 30} more in JSON output")
    repositories = [
        (file["path"], repository)
        for file in report["files"] for repository in file.get("repositories", [])
    ]
    if repositories:
        lines.extend(["", f"Repositories ({len(repositories)}):"])
        for file_path, repository in repositories[:30]:
            lines.append(
                f"  {repository['name']} → {repository['entity']}  {file_path}:{repository['line']}"
            )
        if len(repositories) > 30:
            lines.append(f"  … {len(repositories) - 30} more in JSON output")
    lines.extend(["", f"Routes ({len(routes)}):"])
    for file_path, route in routes[:30]:
        view = route.get("view")
        view_location = f" [{view['path']}:{view['line']}]" if view else ""
        framework = f"{route['framework']} " if route.get("framework") else ""
        lines.append(
            f"  {framework}{route['method']} {route['path']} → {route['handler']}{view_location}  {file_path}:{route['line']}"
        )
    if len(routes) > 30:
        lines.append(f"  … {len(routes) - 30} more in JSON output")
    imports = [
        (file["path"], item)
        for file in report["files"]
        for item in file.get("imports", [])
    ]
    if imports:
        lines.extend(["", f"Module references ({len(imports)}):"])
        for file_path, item in imports[:30]:
            marker = " type" if item.get("typeOnly") else ""
            lines.append(
                f"  {file_path}:{item['line']} → {item['specifier']} ({item['kind']}{marker})"
            )
        if len(imports) > 30:
            lines.append(f"  … {len(imports) - 30} more in JSON output")
    packages = report.get("packages", [])
    if packages:
        lines.extend(["", f"Node packages ({len(packages)}):"])
        for package in packages[:30]:
            name = package.get("name") or package["path"]
            lines.append(f"  {name}  {package['path']}")
            for entry in package.get("entrypoints", [])[:10]:
                lines.append(f"    {entry['field']}: {entry['path']}")
        if len(packages) > 30:
            lines.append(f"  … {len(packages) - 30} more in JSON output")
    project_map = report.get("projectMap", {})
    connections = [
        edge for edge in project_map.get("edges", [])
        if edge["kind"] not in {"contains", "declares"}
    ]
    if connections:
        nodes = {node["id"]: node for node in project_map["nodes"]}
        lines.extend(["", f"Connections ({len(connections)}):"])
        for edge in connections[:30]:
            source = nodes[edge["source"]]
            target = nodes[edge["target"]]
            source_label = source["label"]
            if "via" in edge:
                if edge["kind"] == "relates_to":
                    source_label += f".{edge['via']}"
                else:
                    source_label += f" ({edge['via']})"
            source_location = f"{source['path']}:{source['line']}" if "line" in source else source["path"]
            target_location = f"{target['path']}:{target['line']}" if "line" in target else target["path"]
            lines.append(
                f"  {source_label} [{source_location}] → {target['label']} [{target_location}]"
                f"  ({edge['kind']})"
            )
        if len(connections) > 30:
            lines.append(f"  … {len(connections) - 30} more in JSON output")
    if report["warnings"]:
        lines.extend(["", f"Warnings ({len(report['warnings'])}):"])
        lines.extend(f"  {warning}" for warning in report["warnings"])
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="byakugan",
        description="Get a quick, static inventory of a project.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    scan = subcommands.add_parser("scan", help="inventory a project directory")
    scan.add_argument("directory", type=Path)
    scan.add_argument("--format", choices=("text", "json"), default="text")
    scan.add_argument("--out", type=Path, help="write the report to a file")
    args = parser.parse_args(argv)

    try:
        report = scan_project(args.directory)
        rendered = (
            json.dumps(report, indent=2, ensure_ascii=False) + "\n"
            if args.format == "json"
            else render_text(report)
        )
        if args.out:
            args.out.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except (OSError, ValueError) as error:
        parser.exit(2, f"byakugan: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
