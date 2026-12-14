"""End-to-end Flask routes in the shared report and project map."""

from pathlib import Path
import tempfile
import unittest

from byakugan.cli import render_text
from byakugan.scan import scan_project


class FlaskIntegrationTests(unittest.TestCase):
    def test_flask_routes_and_handlers_reach_the_project_map(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-flask-scan-") as directory:
            root = Path(directory)
            (root / "app.py").write_text(
                "raise RuntimeError('project source must not run')\n"
                "from flask import Flask\n"
                "app = Flask(__name__)\n"
                "@app.get('/health')\n"
                "def health(): return 'ok'\n"
                "@app.route('/books', methods=['GET', 'POST'])\n"
                "def books(): return []\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["routes"], 3)
        self.assertEqual(report["summary"]["resolvedViews"], 3)
        self.assertEqual(
            [item["name"] for item in report["summary"]["frameworks"]],
            ["Flask"],
        )
        self.assertEqual(
            [(route["method"], route["path"]) for route in report["files"][0]["routes"]],
            [("GET", "/health"), ("GET", "/books"), ("POST", "/books")],
        )
        nodes = {node["id"] for node in report["projectMap"]["nodes"]}
        handles = [
            edge for edge in report["projectMap"]["edges"]
            if edge["kind"] == "handles"
        ]
        self.assertEqual(
            {edge["source"] for edge in handles},
            {f"route:flask:app.py:{index}" for index in range(3)},
        )
        self.assertTrue(all(edge["source"] in nodes and edge["target"] in nodes for edge in handles))
        rendered = render_text(report)
        self.assertIn("Flask GET /health", rendered)
        self.assertIn("Connections (3):", rendered)

    def test_imported_blueprint_mount_appears_in_the_report(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-flask-mount-") as directory:
            root = Path(directory)
            (root / "api").mkdir()
            (root / "api" / "routes.py").write_text(
                "from flask import Blueprint\n"
                "bp = Blueprint('api', __name__)\n"
                "@bp.get('/items')\n"
                "def items(): return []\n",
                encoding="utf-8",
            )
            (root / "app.py").write_text(
                "from flask import Flask\n"
                "from api.routes import bp\n"
                "app = Flask(__name__)\n"
                "app.register_blueprint(bp, url_prefix='/v1')\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertIn({
            "source": "flask:app:app.py:3:app",
            "target": "flask:blueprint:api/routes.py:2:bp",
            "kind": "mounts",
            "via": "prefix=/v1",
        }, report["projectMap"]["edges"])
        self.assertIn("prefix=/v1", render_text(report))
        self.assertEqual(report["files"][0]["routes"][0]["path"], "/items")


if __name__ == "__main__":
    unittest.main()
