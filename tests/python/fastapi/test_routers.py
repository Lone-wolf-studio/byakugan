"""Behavior tests for static FastAPI app and router connections."""

import unittest

from byakugan.project_map import ProjectMap
from byakugan.python.fastapi import extract_fastapi_routes
from byakugan.python.fastapi.routers_crawler import add_fastapi_router_connections


def _project(sources: dict[str, str]) -> tuple[ProjectMap, list[dict], dict[str, bytes]]:
    project_map = ProjectMap()
    files: list[dict] = []
    encoded = {path: source.encode() for path, source in sources.items()}
    for path, source in encoded.items():
        routes = extract_fastapi_routes(path, source)["routes"]
        files.append({"path": path, "language": "Python", "routes": routes})
        project_map.add_node(f"file:{path}", "file", path, path, language="Python")
        for index, route in enumerate(routes):
            route_id = f"route:fastapi:{path}:{index}"
            project_map.add_node(
                route_id, "route", f"{route['method']} {route['path']}", path,
                line=route["line"], language="Python",
            )
            project_map.add_edge(f"file:{path}", route_id, "contains")
    return project_map, files, encoded


class FastAPIRouterConnectionTests(unittest.TestCase):
    def test_same_file_owners_declare_routes_and_preserve_multiple_mounts(self):
        project_map, files, sources = _project({
            "api/main.py": (
                "raise RuntimeError('project source must not run')\n"
                "from fastapi import FastAPI, APIRouter\n"
                "app = FastAPI()\n"
                "router = APIRouter(prefix='/items')\n"
                "@router.get('/')\n"
                "def list_items(): return []\n"
                "@app.get('/health')\n"
                "def health(): return True\n"
                "app.include_router(router, prefix='/api')\n"
                "app.include_router(router, prefix='/public')\n"
                "app.include_router(router=router)\n"
            ),
        })
        self.assertEqual(
            [(route["path"], route["owner"]) for route in files[0]["routes"]],
            [("/", "router"), ("/health", "app")],
        )

        self.assertGreater(add_fastapi_router_connections(project_map, files, sources), 0)
        edges = project_map.as_dict()["edges"]
        app_id = "fastapi:app:api/main.py:3:app"
        router_id = "fastapi:router:api/main.py:4:router"
        self.assertIn({
            "source": app_id, "target": "route:fastapi:api/main.py:1", "kind": "declares",
        }, edges)
        self.assertIn({
            "source": router_id, "target": "route:fastapi:api/main.py:0", "kind": "declares",
        }, edges)
        self.assertEqual(
            {edge.get("via") for edge in edges
             if edge["kind"] == "includes"
             and edge["source"] == app_id and edge["target"] == router_id},
            {"prefix=/api", "prefix=/public", None},
        )
        self.assertIn({
            "source": "file:api/main.py", "target": router_id, "kind": "contains",
        }, edges)
        self.assertEqual(add_fastapi_router_connections(project_map, files, sources), 0)

    def test_unique_cross_file_imports_link_to_router(self):
        project_map, files, sources = _project({
            "api/main.py": (
                "from fastapi import FastAPI\n"
                "from .routes import router as direct_router\n"
                "from . import routes\n"
                "app = FastAPI()\n"
                "app.include_router(direct_router, prefix='/v1')\n"
                "app.include_router(routes.router)\n"
            ),
            "api/routes.py": (
                "from fastapi import APIRouter\n"
                "router = APIRouter()\n"
                "@router.get('/books')\n"
                "def books(): return []\n"
            ),
        })

        add_fastapi_router_connections(project_map, files, sources)
        app_id = "fastapi:app:api/main.py:4:app"
        router_id = "fastapi:router:api/routes.py:2:router"
        self.assertEqual(
            {edge.get("via") for edge in project_map.as_dict()["edges"]
             if edge["kind"] == "includes"
             and edge["source"] == app_id and edge["target"] == router_id},
            {"prefix=/v1", None},
        )

    def test_dynamic_ambiguous_and_out_of_order_includes_stay_unlinked(self):
        project_map, files, sources = _project({
            "main.py": (
                "from fastapi import FastAPI, APIRouter\n"
                "from app.routes import router as ambiguous\n"
                "app = FastAPI()\n"
                "local = APIRouter()\n"
                "prefix = '/api'\n"
                "app.include_router(ambiguous)\n"
                "app.include_router(make_router())\n"
                "app.include_router(local, prefix=prefix)\n"
                "app.include_router(local, router=local)\n"
                "app.include_router(local, prefix='/v1', **{'prefix': '/v2'})\n"
                "app.include_router(later)\n"
                "later = APIRouter()\n"
            ),
            "service_a/app/routes.py": (
                "from fastapi import APIRouter\nrouter = APIRouter()\n"
            ),
            "service_b/app/routes.py": (
                "from fastapi import APIRouter\nrouter = APIRouter()\n"
            ),
        })

        add_fastapi_router_connections(project_map, files, sources)
        self.assertFalse(any(
            edge["kind"] == "includes" for edge in project_map.as_dict()["edges"]
        ))
        self.assertTrue(all(
            edge["source"] in {node["id"] for node in project_map.as_dict()["nodes"]}
            and edge["target"] in {node["id"] for node in project_map.as_dict()["nodes"]}
            for edge in project_map.as_dict()["edges"]
        ))


if __name__ == "__main__":
    unittest.main()
