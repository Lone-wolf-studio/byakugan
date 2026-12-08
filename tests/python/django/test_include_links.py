"""Behavior tests for links from Django include routes to URL modules."""

from pathlib import Path
import tempfile
import unittest

from byakugan.cli import render_text
from byakugan.scan import scan_project


class DjangoIncludeLinkTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory(prefix="byakugan-includes-")
        self.addCleanup(temporary_directory.cleanup)
        self.root = Path(temporary_directory.name)

    def write(self, relative_path, content):
        target = self.root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def include_edges(self):
        return [
            edge for edge in scan_project(self.root)["projectMap"]["edges"]
            if edge["kind"] == "includes"
        ]

    def test_literal_include_links_to_one_scanned_url_module(self):
        self.write(
            "config/urls.py",
            "from django.urls import path, include as mount\n"
            "urlpatterns = [path('api/', mount('api.urls'))]\n",
        )
        self.write(
            "api/urls.py",
            "raise RuntimeError('project code must not run')\n"
            "from django.urls import path\n"
            "urlpatterns = [path('ping/', lambda request: None)]\n",
        )

        report = scan_project(self.root)
        self.assertEqual(report["projectMap"]["edges"], scan_project(self.root)["projectMap"]["edges"])
        self.assertIn({
            "source": "route:config/urls.py:0",
            "target": "file:api/urls.py",
            "kind": "includes",
        }, report["projectMap"]["edges"])
        self.assertIn("(includes)", render_text(report))
        self.assertIn("api/urls.py", render_text(report))

    def test_dynamic_missing_and_ambiguous_modules_stay_unlinked(self):
        self.write(
            "config/urls.py",
            "from django.urls import path, include\n"
            "module_name = 'api.urls'\n"
            "urlpatterns = [\n"
            "    path('dynamic/', include(module_name)),\n"
            "    path('missing/', include('missing.urls')),\n"
            "    path('ambiguous/', include('api.urls')),\n"
            "]\n",
        )
        self.write("service_a/api/urls.py", "urlpatterns = []\n")
        self.write("service_b/api/urls.py", "urlpatterns = []\n")

        report = scan_project(self.root)
        self.assertEqual(report["summary"]["routes"], 3)
        self.assertEqual(self.include_edges(), [])
        self.assertTrue(all(
            "view" not in route
            for file in report["files"]
            for route in file.get("routes", [])
        ))


if __name__ == "__main__":
    unittest.main()
