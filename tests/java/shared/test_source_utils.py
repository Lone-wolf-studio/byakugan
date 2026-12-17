"""Static Java source facts shared by framework crawlers."""

import unittest

from byakugan.java.shared.declarations_crawler import crawl_java_source
from byakugan.java.shared.tokens import tokenize


class JavaLexerTests(unittest.TestCase):
    def test_comments_chars_and_text_blocks_cannot_create_source_facts(self):
        source = '''// import fake.Line;
/* class Hidden {} */
class Real {
  char quote = '\\'';
  String content = "import fake.String; class AlsoHidden {}";
  String text = """
      import fake.Block;
      class BlockHidden {}
      """;
}
'''
        result = crawl_java_source("Real.java", source)
        self.assertEqual(result["types"], [{"name": "Real", "kind": "class", "line": 3}])
        self.assertEqual(result["imports"], [])
        self.assertEqual(result["warnings"], [])
        kinds = {token.kind for token in tokenize(source)}
        self.assertIn("char", kinds)
        self.assertIn("text-block", kinds)

    def test_string_decoding_and_line_positions(self):
        tokens = tokenize(b'// comment\r\nString path = "/users\\057{id}";\r\nString bad = "bad\\q";')
        literals = [token for token in tokens if token.kind == "string"]
        self.assertEqual([(token.value, token.line) for token in literals], [("/users/{id}", 2)])
        self.assertEqual([token.line for token in tokens if token.kind == "invalid"], [3])


class JavaDeclarationsTests(unittest.TestCase):
    def test_package_imports_and_top_level_type_kinds(self):
        result = crawl_java_source("src/Example.java", '''
package com.example.app;
import com.example.model.User;
import com.example.model.*;
import static com.example.helper.Names.DEFAULT;
import static com.example.helper.Names.*;
public class Example { static class Nested {} }
interface Finder {}
enum Status { READY }
record UserRecord(String name) {}
''')
        self.assertEqual(result["package"], "com.example.app")
        self.assertEqual(result["imports"], [
            {"name": "com.example.model.User", "line": 3, "static": False, "wildcard": False},
            {"name": "com.example.model", "line": 4, "static": False, "wildcard": True},
            {"name": "com.example.helper.Names.DEFAULT", "line": 5, "static": True, "wildcard": False},
            {"name": "com.example.helper.Names", "line": 6, "static": True, "wildcard": True},
        ])
        self.assertEqual(result["types"], [
            {"name": "Example", "kind": "class", "line": 7},
            {"name": "Finder", "kind": "interface", "line": 8},
            {"name": "Status", "kind": "enum", "line": 9},
            {"name": "UserRecord", "kind": "record", "line": 10},
        ])

    def test_malformed_and_ambiguous_declarations_are_not_guessed(self):
        result = crawl_java_source("Bad.java", '''
package example.one;
package example.two;
import bad..Name;
class Real {}
''')
        self.assertIsNone(result["package"])
        self.assertEqual(result["imports"], [])
        self.assertEqual(result["types"], [{"name": "Real", "kind": "class", "line": 5}])
        self.assertEqual(result["warnings"], ["Ambiguous Java package declaration in Bad.java"])


if __name__ == "__main__":
    unittest.main()
