"""Java project connections use package and import declarations."""

from pathlib import Path
import tempfile
import unittest

from byakugan.scan import scan_project


class JavaProjectMapTests(unittest.TestCase):
    def test_import_relationship_and_repository_links(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-java-map-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "Author.java").write_text(
                "package demo.people;\n@Entity public class Author { @Id Long id; }",
                encoding="utf-8",
            )
            (root / "src" / "Book.java").write_text(
                "package demo.books;\n"
                "import demo.people.Author;\n"
                "@Entity public class Book { @ManyToOne Author author; }",
                encoding="utf-8",
            )
            (root / "src" / "BookRepository.java").write_text(
                "package demo.books;\n"
                "public interface BookRepository extends JpaRepository<Book, Long> {}",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["resolvedJavaImports"], 1)
        self.assertEqual(report["summary"]["resolvedEntityRelationships"], 1)
        self.assertEqual(report["summary"]["resolvedRepositories"], 1)
        nodes = report["projectMap"]["nodes"]
        entities = {node["label"]: node["id"] for node in nodes if node["kind"] == "entity"}
        repository = next(node["id"] for node in nodes if node["kind"] == "repository")
        edges = report["projectMap"]["edges"]
        self.assertIn(
            {"source": "file:src/Book.java", "target": "file:src/Author.java",
             "kind": "imports", "via": "demo.people.Author"}, edges,
        )
        self.assertIn(
            {"source": entities["Book"], "target": entities["Author"],
             "kind": "relates_to", "via": "author"}, edges,
        )
        self.assertIn(
            {"source": repository, "target": entities["Book"], "kind": "manages"}, edges,
        )

    def test_duplicate_qualified_type_is_left_unlinked(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-java-map-") as directory:
            root = Path(directory)
            (root / "one").mkdir()
            (root / "two").mkdir()
            (root / "one" / "Author.java").write_text(
                "package demo; @Entity class Author {}", encoding="utf-8",
            )
            (root / "two" / "Author.java").write_text(
                "package demo; @Entity class Author {}", encoding="utf-8",
            )
            (root / "Book.java").write_text(
                "package demo; @Entity class Book { @ManyToOne Author author; }",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["resolvedEntityRelationships"], 0)
        self.assertFalse(any(
            edge["kind"] == "relates_to" for edge in report["projectMap"]["edges"]
        ))


if __name__ == "__main__":
    unittest.main()
