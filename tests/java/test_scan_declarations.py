"""Java declarations appear in the complete static project inventory."""

from pathlib import Path
import tempfile
import unittest

from byakugan.cli import render_text
from byakugan.scan import scan_project


class JavaDeclarationScanTests(unittest.TestCase):
    def test_java_package_imports_and_types_are_reported(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-java-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "Book.java").write_text(
                "package example.domain;\npublic class Book {}\n", encoding="utf-8",
            )
            (root / "src" / "Library.java").write_text(
                "package example.web;\n"
                "import example.domain.Book;\n"
                "import java.util.*;\n"
                "// class Ghost {}\n"
                "public class Library { Book book; }\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["javaTypes"], 2)
        by_path = {item["path"]: item for item in report["files"]}
        library = by_path["src/Library.java"]["java"]
        self.assertEqual(library["package"], "example.web")
        self.assertEqual([item["name"] for item in library["types"]], ["Library"])
        self.assertEqual(
            [(item["name"], item["wildcard"]) for item in library["imports"]],
            [("example.domain.Book", False), ("java.util", True)],
        )
        self.assertIn("Java types (2):", render_text(report))


if __name__ == "__main__":
    unittest.main()
