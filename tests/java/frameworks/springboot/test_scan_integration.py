"""Spring MVC controller routes in the full project report."""

from pathlib import Path
import tempfile
import unittest

from byakugan.scan import scan_project


class SpringScanTests(unittest.TestCase):
    def test_controller_route_and_method_are_connected(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-spring-") as directory:
            root = Path(directory)
            source = root / "src" / "BookController.java"
            source.parent.mkdir()
            source.write_text(
                "package demo;\n"
                "import org.springframework.web.bind.annotation.*;\n"
                "@RestController\n"
                "@RequestMapping(\"/books\")\n"
                "public class BookController {\n"
                "  @GetMapping(\"/{id}\")\n"
                "  public String show() { return \"ok\"; }\n"
                "}\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["routes"], 1)
        self.assertEqual(report["summary"]["resolvedViews"], 1)
        self.assertIn("Spring Boot", {item["name"] for item in report["summary"]["frameworks"]})
        file = report["files"][0]
        self.assertEqual(file["routes"][0]["path"], "/books/{id}")
        self.assertEqual(file["routes"][0]["handler"], "BookController.show")
        edges = report["projectMap"]["edges"]
        self.assertIn(
            {"source": "java-type:src/BookController.java:5:BookController",
             "target": "route:springboot:src/BookController.java:0", "kind": "serves"},
            edges,
        )
        self.assertIn(
            {"source": "route:springboot:src/BookController.java:0",
             "target": "java-method:src/BookController.java:7:BookController:show", "kind": "handles"},
            edges,
        )


if __name__ == "__main__":
    unittest.main()
