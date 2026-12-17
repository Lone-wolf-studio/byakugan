"""JPA facts in the complete static project report."""

from pathlib import Path
import tempfile
import unittest

from byakugan.cli import render_text
from byakugan.scan import scan_project


class JpaScanIntegrationTests(unittest.TestCase):
    def test_entity_and_repository_appear_in_report(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-jpa-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "Book.java").write_text(
                "package example;\n"
                "@Entity public class Book { @Id private Long id; private String title; }\n",
                encoding="utf-8",
            )
            (root / "src" / "BookRepository.java").write_text(
                "package example;\n"
                "public interface BookRepository extends JpaRepository<Book, Long> {}\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["entities"], 1)
        self.assertEqual(report["summary"]["repositories"], 1)
        self.assertIn("JPA", {item["name"] for item in report["summary"]["frameworks"]})
        entities = [entity for file in report["files"] for entity in file.get("entities", [])]
        self.assertEqual(entities[0]["name"], "Book")
        self.assertEqual([field["name"] for field in entities[0]["fields"]], ["id", "title"])
        self.assertIn("JPA entities (1):", render_text(report))
        self.assertIn("Repositories (1):", render_text(report))


if __name__ == "__main__":
    unittest.main()
