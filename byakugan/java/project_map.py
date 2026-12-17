"""Connect Java declarations, Spring routes, and JPA relationships."""

from __future__ import annotations

from ..project_map import ProjectMap


class _JavaTypes:
    def __init__(self, files: list[dict[str, object]]) -> None:
        self.by_fqn: dict[str, list[tuple[str, str]]] = {}
        self.by_declaration: dict[tuple[str, str, int], str] = {}
        self.packages: dict[str, str] = {}
        self.imports: dict[str, list[dict[str, object]]] = {}
        self.entity_ids: set[str] = set()
        self.controller_ids: set[str] = set()
        self.repository_ids: set[str] = set()
        for file in files:
            path, java = file.get("path"), file.get("java")
            if not isinstance(path, str) or not isinstance(java, dict):
                continue
            package = java.get("package")
            self.packages[path] = package if isinstance(package, str) else ""
            imports = java.get("imports")
            self.imports[path] = imports if isinstance(imports, list) else []
            entities = {
                (item.get("name"), item.get("line"))
                for item in file.get("entities", []) if isinstance(item, dict)
            }
            controllers = {
                (item.get("name"), item.get("line"))
                for item in file.get("spring", {}).get("controllers", [])
                if isinstance(item, dict)
            }
            repositories = {
                (item.get("name"), item.get("line"))
                for item in file.get("repositories", []) if isinstance(item, dict)
            }
            for item in java.get("types", []):
                name, line = item.get("name"), item.get("line")
                if not isinstance(name, str) or not isinstance(line, int):
                    continue
                node_id = f"java-type:{path}:{line}:{name}"
                self.by_declaration[(path, name, line)] = node_id
                fqn = f"{self.packages[path]}.{name}" if self.packages[path] else name
                self.by_fqn.setdefault(fqn, []).append((path, node_id))
                if (name, line) in entities:
                    self.entity_ids.add(node_id)
                if (name, line) in controllers:
                    self.controller_ids.add(node_id)
                if (name, line) in repositories:
                    self.repository_ids.add(node_id)

    def declaration(self, path: str, name: object, line: object) -> str | None:
        return self.by_declaration.get((path, name, line)) if isinstance(name, str) and isinstance(line, int) else None

    def _unique(self, fqn: str) -> tuple[str, str] | None:
        matches = self.by_fqn.get(fqn, [])
        return matches[0] if len(matches) == 1 else None

    def resolve(self, importer: str, reference: object) -> tuple[str, str] | None:
        """Use exact declarations, explicit imports, or the declaring package."""
        if not isinstance(reference, str) or not reference:
            return None
        if "." in reference:
            return self._unique(reference)
        explicit = [
            item["name"] for item in self.imports.get(importer, [])
            if isinstance(item, dict) and item.get("static") is not True
            and item.get("wildcard") is not True
            and isinstance(item.get("name"), str)
            and item["name"].rsplit(".", 1)[-1] == reference
        ]
        if explicit:
            return self._unique(explicit[0]) if len(set(explicit)) == 1 else None
        package = self.packages.get(importer, "")
        fqn = f"{package}.{reference}" if package else reference
        return self._unique(fqn)


def add_java_to_map(
    project_map: ProjectMap, files: list[dict[str, object]],
) -> dict[str, int]:
    """Add Java graph nodes and only connections with known source targets."""
    types = _JavaTypes(files)
    for file in files:
        path, java = file.get("path"), file.get("java")
        if not isinstance(path, str) or not isinstance(java, dict):
            continue
        for item in java.get("types", []):
            name, line = item.get("name"), item.get("line")
            node_id = types.declaration(path, name, line)
            if node_id is None:
                continue
            kind = (
                "entity" if node_id in types.entity_ids else
                "controller" if node_id in types.controller_ids else
                "repository" if node_id in types.repository_ids else
                "java-type"
            )
            project_map.add_node(node_id, kind, name, path, line=line, language="Java")
            project_map.add_edge(f"file:{path}", node_id, "contains")

    resolved_imports = 0
    resolved_relationships = 0
    resolved_repositories = 0
    for file in files:
        path, java = file.get("path"), file.get("java")
        if not isinstance(path, str) or not isinstance(java, dict):
            continue
        for item in java.get("imports", []):
            if not isinstance(item, dict) or item.get("static") or item.get("wildcard"):
                continue
            target = types._unique(item.get("name")) if isinstance(item.get("name"), str) else None
            if target is None or target[0] == path:
                continue
            project_map.add_edge(f"file:{path}", f"file:{target[0]}", "imports", via=item["name"])
            resolved_imports += 1

        spring = file.get("spring")
        controllers = spring.get("controllers", []) if isinstance(spring, dict) else []
        controller_ids = {
            item.get("name"): types.declaration(path, item.get("name"), item.get("line"))
            for item in controllers if isinstance(item, dict)
        }
        for index, route in enumerate(file.get("routes", [])):
            if not isinstance(route, dict) or route.get("framework") != "Spring Boot":
                continue
            route_id = f"route:springboot:{path}:{index}"
            project_map.add_node(
                route_id, "route", f"Spring Boot {route['method']} {route['path']}",
                path, line=route["line"], language="Java",
            )
            project_map.add_edge(f"file:{path}", route_id, "contains")
            controller_id = controller_ids.get(route.get("controller"))
            if controller_id:
                project_map.add_edge(controller_id, route_id, "serves")
            view = route.get("view")
            if isinstance(view, dict) and view.get("path") == path:
                name, line = view.get("name"), view.get("line")
                if isinstance(name, str) and isinstance(line, int):
                    method_id = f"java-method:{path}:{line}:{route.get('controller')}:{name}"
                    project_map.add_node(method_id, "method", name, path, line=line, language="Java")
                    if controller_id:
                        project_map.add_edge(controller_id, method_id, "contains")
                    else:
                        project_map.add_edge(f"file:{path}", method_id, "contains")
                    project_map.add_edge(route_id, method_id, "handles")

        for entity in file.get("entities", []):
            if not isinstance(entity, dict):
                continue
            source_id = types.declaration(path, entity.get("name"), entity.get("line"))
            if source_id not in types.entity_ids:
                continue
            for relationship in entity.get("relationships", []):
                if not isinstance(relationship, dict):
                    continue
                target = types.resolve(path, relationship.get("target"))
                if target is None or target[1] not in types.entity_ids:
                    continue
                field = relationship.get("field")
                if not isinstance(field, str):
                    continue
                project_map.add_edge(source_id, target[1], "relates_to", via=field)
                resolved_relationships += 1

        for repository in file.get("repositories", []):
            if not isinstance(repository, dict):
                continue
            source_id = types.declaration(path, repository.get("name"), repository.get("line"))
            target = types.resolve(path, repository.get("entity"))
            if source_id not in types.repository_ids or target is None or target[1] not in types.entity_ids:
                continue
            project_map.add_edge(source_id, target[1], "manages")
            resolved_repositories += 1
    return {
        "resolvedJavaImports": resolved_imports,
        "resolvedEntityRelationships": resolved_relationships,
        "resolvedRepositories": resolved_repositories,
    }
