"""Keep Django analysis separate from other Python web frameworks."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from byakugan.project_map import ProjectMap
from byakugan.python.django.model_usage import add_django_view_model_connections
from byakugan.python.django.project_map import add_django_to_map
from byakugan.scan import scan_project


class FrameworkIsolationTests(unittest.TestCase):
    def test_flask_route_does_not_create_django_evidence_or_view_link(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-frameworks-") as directory:
            root = Path(directory)
            (root / "app.py").write_text(
                "from flask import Flask\nfrom views import home\napp = Flask(__name__)\n",
                encoding="utf-8",
            )
            (root / "views.py").write_text("def home():\n    return None\n", encoding="utf-8")

            def findings(path, source):
                if path == "app.py":
                    return {"models": [], "routes": [{
                        "path": "/", "method": "GET", "handler": "home", "line": 3,
                        "kind": "route", "framework": "Flask",
                    }], "warnings": []}
                return {"models": [], "routes": [], "warnings": []}

            with patch("byakugan.scan.analyze_django", side_effect=findings):
                report = scan_project(root)

        self.assertEqual(report["summary"]["routes"], 1)
        self.assertEqual(report["summary"]["resolvedViews"], 0)
        self.assertEqual([item["name"] for item in report["summary"]["frameworks"]], ["Flask"])
        self.assertNotIn("view", report["files"][0]["routes"][0])
        self.assertNotIn("route:app.py:0", {node["id"] for node in report["projectMap"]["nodes"]})

    def test_flask_view_does_not_create_django_model_usage_edge(self):
        files = [
            {"path": "app/models.py", "language": "Python", "models": [{
                "name": "Book", "line": 2, "fields": [], "relationships": [],
            }]},
            {"path": "app/views.py", "language": "Python"},
            {"path": "app/routes.py", "language": "Python", "routes": [{
                "path": "/", "method": "GET", "handler": "home", "line": 3,
                "kind": "route", "framework": "Flask",
                "view": {"path": "app/views.py", "name": "home", "line": 2, "kind": "function"},
            }]},
        ]
        project_map = ProjectMap()
        for file in files:
            path = file["path"]
            project_map.add_node(f"file:{path}", "file", path, path, language="Python")
        add_django_to_map(project_map, files)
        project_map.add_node("view:app/views.py:2:home", "view", "home", "app/views.py", line=2)
        sources = {
            "app/models.py": b"from django.db import models\nclass Book(models.Model):\n    pass\n",
            "app/views.py": b"from .models import Book\ndef home():\n    return Book.objects.all()\n",
        }

        self.assertEqual(add_django_view_model_connections(project_map, files, sources), 0)
        self.assertNotIn("route:app/routes.py:0", {
            node["id"] for node in project_map.as_dict()["nodes"]
        })
        self.assertFalse(any(edge["kind"] == "uses" for edge in project_map.as_dict()["edges"]))


if __name__ == "__main__":
    unittest.main()
