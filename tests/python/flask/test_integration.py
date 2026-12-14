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


if __name__ == "__main__":
    unittest.main()
