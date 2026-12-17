"""Static entity and repository discovery from Java declarations."""

import unittest

from byakugan.java.frameworks.jpa.entities_crawler import crawl_jpa_source


class JpaCrawlerTests(unittest.TestCase):
    def test_entity_fields_and_relationship_targets(self):
        source = """
package example.books;
import jakarta.persistence.*;
import java.util.List;
import java.util.Set;

@Entity
public class Book {
    @Id private Long id;
    private String title;
    @ManyToOne private Author author;
    @OneToMany(mappedBy = "book") private List<Review> reviews;
    @ManyToMany(targetEntity = Tag.class) private Set<Tag> tags;
    @Transient private String cachedName;
    private static int count;
    public String getTitle() { return title; }
}
"""
        result = crawl_jpa_source("src/Book.java", source)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["repositories"], [])
        self.assertEqual(len(result["entities"]), 1)
        entity = result["entities"][0]
        self.assertEqual((entity["name"], entity["line"]), ("Book", 8))
        self.assertEqual(
            [(field["name"], field["type"]) for field in entity["fields"]],
            [
                ("id", "Long"), ("title", "String"), ("author", "Author"),
                ("reviews", "List<Review>"), ("tags", "Set<Tag>"),
            ],
        )
        self.assertTrue(entity["fields"][0]["primaryKey"])
        self.assertEqual(
            [(item["field"], item["kind"], item["target"]) for item in entity["relationships"]],
            [
                ("author", "ManyToOne", "Author"),
                ("reviews", "OneToMany", "Review"),
                ("tags", "ManyToMany", "Tag"),
            ],
        )

    def test_repository_interfaces_and_unrelated_declarations(self):
        source = """
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.repository.CrudRepository;
interface BookRepository extends JpaRepository<Book, Long> {}
interface AuthorRepository extends CrudRepository<example.Author, java.util.UUID> {}
interface Other {}
class NameOnly { String value; }
"""
        result = crawl_jpa_source("src/Repositories.java", source)
        self.assertEqual(result["entities"], [])
        self.assertEqual(result["repositories"], [
            {"name": "BookRepository", "line": 4, "entity": "Book", "kind": "JpaRepository"},
            {"name": "AuthorRepository", "line": 5, "entity": "example.Author", "kind": "CrudRepository"},
        ])

    def test_comments_strings_and_nested_types_do_not_become_entities(self):
        source = '''
// @Entity class Phantom {}
String text = "@Entity class Ghost {}";
class Outer {
    @Entity class Nested { Long id; }
}
@jakarta.persistence.Entity
public class Real {
    private int value;
    private transient String ignored;
}
'''
        result = crawl_jpa_source("src/Real.java", source)
        self.assertEqual(
            [(item["name"], [field["name"] for field in item["fields"]]) for item in result["entities"]],
            [("Real", ["value"])],
        )

    def test_uncertain_collection_target_is_not_guessed(self):
        source = """
@Entity class Library {
  @OneToMany private List<?> unknown;
  @OneToMany(targetEntity = User.class) private List raw;
}
"""
        result = crawl_jpa_source("Library.java", source)
        entity = result["entities"][0]
        self.assertEqual(
            entity["relationships"],
            [{"field": "raw", "target": "User", "kind": "OneToMany", "line": 4}],
        )

    def test_repository_must_be_direct_superinterface(self):
        source = """
interface Bogus extends Wrapper<JpaRepository<Book, Long>> {}
interface Real extends Wrapper<String>, CrudRepository<Book, Long> {}
"""
        result = crawl_jpa_source("src/Repositories.java", source)
        self.assertEqual(result["repositories"], [
            {"name": "Real", "line": 3, "entity": "Book", "kind": "CrudRepository"},
        ])

    def test_explicit_non_jpa_annotation_import_does_not_create_entity_or_relation(self):
        source = """
import com.acme.Entity;
import com.acme.OneToMany;
@Entity class Fake { String ignored; }
@jakarta.persistence.Entity class Real {
    @OneToMany private List<Other> unrelated;
    @jakarta.persistence.ManyToOne private Owner owner;
}
"""
        result = crawl_jpa_source("src/Real.java", source)
        self.assertEqual([item["name"] for item in result["entities"]], ["Real"])
        self.assertEqual(
            result["entities"][0]["relationships"],
            [{"field": "owner", "target": "Owner", "kind": "ManyToOne", "line": 7}],
        )

    def test_foreign_repository_type_is_not_spring_data(self):
        result = crawl_jpa_source("Repos.java", """
import com.acme.JpaRepository;
interface Fake extends JpaRepository<Book, Long> {}
interface AlsoFake extends com.acme.CrudRepository<Book, Long> {}
interface Real extends org.springframework.data.jpa.repository.JpaRepository<Book, Long> {}
""")
        self.assertEqual(
            [(item["name"], item["entity"]) for item in result["repositories"]],
            [("Real", "Book")],
        )


if __name__ == "__main__":
    unittest.main()
