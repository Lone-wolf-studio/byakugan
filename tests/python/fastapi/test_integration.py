"""End-to-end FastAPI routes in the shared report and project map."""

from pathlib import Path
import tempfile
import unittest

from byakugan.cli import render_text
from byakugan.scan import scan_project


class FastAPIIntegrationTests(unittest.TestCase):
    def test_fastapi_routes_and_handlers_reach_the_project_map(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-fastapi-scan-") as directory:
            root = Path(directory)
            (root / "api.py").write_text(
                "raise RuntimeError('project source must not run')\n"
                "from fastapi import FastAPI, APIRouter\n"
                "app = FastAPI()\n"
                "router = APIRouter(prefix='/v1')\n"
                "@app.get('/health')\n"
                "async def health(): return True\n"
                "@router.post('/items')\n"
                "def create_item(): return None\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["routes"], 2)
        self.assertEqual(report["summary"]["resolvedViews"], 2)
        self.assertEqual(
            [item["name"] for item in report["summary"]["frameworks"]],
            ["FastAPI"],
        )
        self.assertEqual(
            [(route["method"], route["path"], route["ownerKind"])
             for route in report["files"][0]["routes"]],
            [("GET", "/health", "app"), ("POST", "/items", "router")],
        )
        handles = {
            edge["source"]: edge["target"]
            for edge in report["projectMap"]["edges"]
            if edge["kind"] == "handles"
        }
        self.assertEqual(handles, {
            "route:fastapi:api.py:0": "view:api.py:6:health",
            "route:fastapi:api.py:1": "view:api.py:8:create_item",
        })
        self.assertIn("FastAPI GET /health", render_text(report))

    def test_flask_and_fastapi_in_one_project_stay_distinct(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-web-scan-") as directory:
            root = Path(directory)
            (root / "flask_app.py").write_text(
                "from flask import Flask\napp = Flask(__name__)\n"
                "@app.get('/flask')\ndef flask_handler(): pass\n",
                encoding="utf-8",
            )
            (root / "fastapi_app.py").write_text(
                "from fastapi import FastAPI\napp = FastAPI()\n"
                "@app.get('/fastapi')\ndef fastapi_handler(): pass\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["routes"], 2)
        self.assertEqual(
            {item["name"] for item in report["summary"]["frameworks"]},
            {"Flask", "FastAPI"},
        )
        self.assertEqual(
            {edge["source"] for edge in report["projectMap"]["edges"]
             if edge["kind"] == "handles"},
            {"route:flask:flask_app.py:0", "route:fastapi:fastapi_app.py:0"},
        )

    def test_imported_router_inclusion_appears_in_the_report(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-fastapi-router-") as directory:
            root = Path(directory)
            (root / "api").mkdir()
            (root / "api" / "routes.py").write_text(
                "from fastapi import APIRouter\n"
                "router = APIRouter(prefix='/items')\n"
                "@router.get('/')\n"
                "def list_items(): return []\n",
                encoding="utf-8",
            )
            (root / "app.py").write_text(
                "from fastapi import FastAPI\n"
                "from api.routes import router\n"
                "app = FastAPI()\n"
                "app.include_router(router, prefix='/api')\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertIn({
            "source": "fastapi:app:app.py:3:app",
            "target": "fastapi:router:api/routes.py:2:router",
            "kind": "includes",
            "via": "prefix=/api",
        }, report["projectMap"]["edges"])
        self.assertIn("prefix=/api", render_text(report))
        self.assertEqual(report["files"][0]["routes"][0]["path"], "/")


if __name__ == "__main__":
    unittest.main()
