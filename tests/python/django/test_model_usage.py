"""Behavior tests for static links from Django views to models they use."""

from pathlib import Path
import tempfile
import unittest

from byakugan.cli import render_text
from byakugan.scan import scan_project


class DjangoModelUsageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="byakugan-model-usage-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, relative_path, source):
        destination = self.root / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(source, encoding="utf-8")

    @staticmethod
    def edges(report, kind):
        return {
            (edge["source"], edge["target"])
            for edge in report["projectMap"]["edges"]
            if edge["kind"] == kind
        }

    def test_routes_connect_to_views_and_only_referenced_imported_models(self):
        self.write(
            "books/models.py",
            "from django.db import models\n"
            "class Book(models.Model):\n"
            "    title = models.CharField(max_length=80)\n"
            "class Unused(models.Model):\n"
            "    pass\n",
        )
        self.write(
            "books/views.py",
            "from .models import Book as Volume, Unused\n"
            "from . import models as entities\n"
            "\n"
            "def list_books(request):\n"
            "    return Volume.objects.all()\n"
            "\n"
            "class BookView:\n"
            "    def get(self, request):\n"
            "        return entities.Book.objects.all()\n",
        )
        self.write(
            "books/urls.py",
            "from django.urls import path\n"
            "from .views import list_books, BookView\n"
            "urlpatterns = [\n"
            "    path('books/', list_books),\n"
            "    path('books/<int:pk>/', BookView.as_view()),\n"
            "]\n",
        )

        report = scan_project(self.root)
        model_id = "model:books/models.py:2:Book"
        list_id = "view:books/views.py:4:list_books"
        class_id = "view:books/views.py:7:BookView"
        self.assertEqual(self.edges(report, "handles"), {
            ("route:books/urls.py:0", list_id),
            ("route:books/urls.py:1", class_id),
        })
        self.assertEqual(self.edges(report, "uses"), {
            (list_id, model_id),
            (class_id, model_id),
        })
        self.assertFalse(any(
            edge["target"] == "model:books/models.py:4:Unused"
            for edge in report["projectMap"]["edges"]
            if edge["kind"] == "uses"
        ))

        rendered = render_text(report)
        self.assertIn("Connections (", rendered)
        self.assertIn("(uses)", rendered)
        self.assertIn("books/views.py:4", rendered)
        self.assertIn("books/models.py:2", rendered)

    def test_shadowed_names_do_not_link_to_imported_models(self):
        self.write(
            "app/models.py",
            "from django.db import models\nclass Book(models.Model):\n    pass\n",
        )
        self.write(
            "app/views.py",
            "from .models import Book\n"
            "from . import models as entities\n"
            "def parameter_shadow(request, Book):\n"
            "    return Book.objects.all()\n"
            "def assignment_shadow(request):\n"
            "    entities = request\n"
            "    return entities.Book.objects.all()\n"
            "def real_usage(request):\n"
            "    return Book.objects.all()\n",
        )
        self.write(
            "app/urls.py",
            "from django.urls import path\n"
            "from .views import parameter_shadow, assignment_shadow, real_usage\n"
            "urlpatterns = [\n"
            "    path('parameter/', parameter_shadow),\n"
            "    path('assignment/', assignment_shadow),\n"
            "    path('real/', real_usage),\n"
            "]\n",
        )

        report = scan_project(self.root)
        self.assertEqual(len(self.edges(report, "handles")), 3)
        self.assertEqual(self.edges(report, "uses"), {
            ("view:app/views.py:8:real_usage", "model:app/models.py:2:Book"),
        })

    def test_missing_and_ambiguous_model_imports_stay_unlinked(self):
        for prefix in ("service_a", "service_b"):
            self.write(
                f"{prefix}/app/models.py",
                "from django.db import models\nclass Book(models.Model):\n    pass\n",
            )
        self.write(
            "service_c/models.py",
            "from django.db import models\nclass Other(models.Model):\n    pass\n",
        )
        self.write(
            "service_c/views.py",
            "from .models import Missing\n"
            "from app.models import Book\n"
            "def missing_view(request):\n"
            "    return Missing.objects.all()\n"
            "def ambiguous_view(request):\n"
            "    return Book.objects.all()\n",
        )
        self.write(
            "config/urls.py",
            "from django.urls import path\n"
            "from service_c.views import missing_view, ambiguous_view\n"
            "urlpatterns = [\n"
            "    path('missing/', missing_view),\n"
            "    path('ambiguous/', ambiguous_view),\n"
            "]\n",
        )

        report = scan_project(self.root)
        self.assertEqual(len(self.edges(report, "handles")), 2)
        self.assertEqual(self.edges(report, "uses"), set())
        nodes = {node["id"] for node in report["projectMap"]["nodes"]}
        self.assertTrue(all(
            edge["source"] in nodes and edge["target"] in nodes
            for edge in report["projectMap"]["edges"]
        ))


if __name__ == "__main__":
    unittest.main()
