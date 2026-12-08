"""A deterministic, language-neutral map of project facts and their connections."""

from __future__ import annotations


class ProjectMap:
    """Collect source locations and only connections with known endpoints."""

    def __init__(self) -> None:
        self._nodes: dict[str, dict[str, object]] = {}
        self._edges: dict[tuple[str, str, str, str | None], dict[str, str]] = {}

    def add_node(
        self,
        node_id: str,
        kind: str,
        label: str,
        path: str,
        *,
        line: int | None = None,
        language: str | None = None,
    ) -> None:
        node: dict[str, object] = {
            "id": node_id,
            "kind": kind,
            "label": label,
            "path": path,
        }
        if line is not None:
            node["line"] = line
        if language is not None:
            node["language"] = language

        previous = self._nodes.get(node_id)
        if previous is not None and previous != node:
            raise ValueError(f"Conflicting project map node: {node_id}")
        self._nodes[node_id] = node

    def add_edge(
        self,
        source: str,
        target: str,
        kind: str,
        *,
        via: str | None = None,
    ) -> None:
        if source not in self._nodes or target not in self._nodes:
            raise ValueError(f"Project map edge has an unknown endpoint: {source} -> {target}")

        edge = {"source": source, "target": target, "kind": kind}
        if via is not None:
            edge["via"] = via
        self._edges[(source, target, kind, via)] = edge

    def as_dict(self) -> dict[str, list[dict[str, object]]]:
        """Return independent, consistently ordered JSON-ready records."""
        return {
            "nodes": [self._nodes[node_id].copy() for node_id in sorted(self._nodes)],
            "edges": [
                self._edges[key].copy()
                for key in sorted(
                    self._edges,
                    key=lambda item: (item[0], item[1], item[2], item[3] is not None, item[3] or ""),
                )
            ],
        }
