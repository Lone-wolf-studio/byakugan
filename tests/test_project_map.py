"""Behavior tests for the shared project map and its CLI output."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from byakugan.cli import main, render_text
from byakugan.scan import scan_project


class ProjectMapTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="byakugan-map-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, relative_path, source):
        destination = self.root / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(source, encoding="utf-8")

    def test_resolved_route_and_model_relationship_are_connections(self):
        self.write(
            "books/models.py",
            "from django.db import models\n"
            "class Author(models.Model):\n"
            "    name = models.CharField(max_length=80)\n"
            "class Book(models.Model):\n"
            "    author = models.ForeignKey('Author', on_delete=models.CASCADE)\n"
            "    missing = models.ForeignKey('Missing', on_delete=models.CASCADE)\n",
        )
        self.write(
            "books/urls.py",
            "from django.urls import path\n"
            "from . import views\n"
            "urlpatterns = [path('books/', views.list_books)]\n",
        )
        self.write("books/views.py", "def list_books(request):\n    return None\n")

        report = scan_project(self.root)
        project_map = report["projectMap"]
        nodes = {node["id"]: node for node in project_map["nodes"]}
        edges = project_map["edges"]

        self.assertEqual(report["schemaVersion"], 1)
        self.assertEqual([file["path"] for file in report["files"]], [
            "books/models.py", "books/urls.py", "books/views.py",
        ])
        self.assertTrue({
            "file:books/models.py",
            "file:books/urls.py",
            "file:books/views.py",
            "model:books/models.py:2:Author",
            "model:books/models.py:4:Book",
            "route:books/urls.py:0",
            "view:books/views.py:1:list_books",
        }.issubset(nodes))
        self.assertIn({
            "source": "route:books/urls.py:0",
            "target": "view:books/views.py:1:list_books",
            "kind": "handles",
        }, edges)
        self.assertTrue(any(
            edge["source"] == "model:books/models.py:4:Book"
            and edge["target"] == "model:books/models.py:2:Author"
            and edge["kind"] == "relates_to"
            and edge.get("via") == "author"
            for edge in edges
        ))
        self.assertFalse(any("Missing" in edge["target"] for edge in edges))
        self.assertTrue(all(edge["source"] in nodes and edge["target"] in nodes for edge in edges))

        text = render_text(report)
        self.assertIn("Connections (", text)
        self.assertIn("books/views.py:1", text)
        self.assertIn("Author", text)

    def test_missing_or_ambiguous_targets_do_not_create_connections(self):
        self.write(
            "books/models.py",
            "from django.db import models\n"
            "class Book(models.Model):\n"
            "    author = models.ForeignKey('Author', on_delete=models.CASCADE)\n",
        )
        for prefix in ("service_a", "service_b"):
            self.write(
                f"{prefix}/app/models.py",
                "from django.db import models\nclass Author(models.Model):\n    pass\n",
            )
            self.write(f"{prefix}/app/views.py", "def home(request):\n    return None\n")
        self.write(
            "config/urls.py",
            "from django.urls import path\n"
            "from app.views import home\n"
            "urlpatterns = [path('home/', home)]\n",
        )

        report = scan_project(self.root)
        nodes = {node["id"] for node in report["projectMap"]["nodes"]}
        edges = report["projectMap"]["edges"]
        self.assertIn("route:config/urls.py:0", nodes)
        self.assertIn("model:books/models.py:2:Book", nodes)
        self.assertFalse(any(edge["kind"] in {"handles", "relates_to"} for edge in edges))
        self.assertTrue(all(edge["source"] in nodes and edge["target"] in nodes for edge in edges))

    def test_routes_on_the_same_line_have_distinct_stable_ids(self):
        self.write(
            "app/urls.py",
            "from django.urls import path\n"
            "from . import views\n"
            "urlpatterns = [path('a/', views.home), path('b/', views.home)]\n",
        )
        self.write("app/views.py", "def home(request):\n    return None\n")

        first = scan_project(self.root)
        second = scan_project(self.root)
        self.assertEqual(first, second)
        project_map = first["projectMap"]
        route_ids = {
            node["id"] for node in project_map["nodes"]
            if node["kind"] == "route"
        }
        self.assertEqual(route_ids, {"route:app/urls.py:0", "route:app/urls.py:1"})
        self.assertEqual({
            edge["source"] for edge in project_map["edges"]
            if edge["kind"] == "handles"
        }, route_ids)

    def test_other_languages_get_file_nodes_and_cli_json_contains_map(self):
        self.write("app.py", "pass\n")
        self.write("main.go", "package main\n")
        self.write("Book.java", "class Book {}\n")
        self.write("App.tsx", "export function App() { return null; }\n")

        report = scan_project(self.root)
        file_nodes = {
            node["id"]: node for node in report["projectMap"]["nodes"]
            if node["kind"] == "file"
        }
        self.assertEqual(set(file_nodes), {
            "file:app.py", "file:main.go", "file:Book.java", "file:App.tsx",
        })
        self.assertEqual({node["language"] for node in file_nodes.values()}, {
            "Python", "Go", "Java", "TypeScript",
        })

        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["scan", str(self.root), "--format", "json"]), 0)
        self.assertEqual(json.loads(output.getvalue())["projectMap"], report["projectMap"])


if __name__ == "__main__":
    unittest.main()
