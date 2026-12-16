"""Node package manifest crawler tests."""

import unittest

from byakugan.javascript.node.package_crawler import crawl_node_package


class NodePackageCrawlerTests(unittest.TestCase):
    def test_literal_entrypoints_and_conditions(self):
        source = b'''{
          "name": "example",
          "type": "module",
          "main": "dist/index.cjs",
          "module": "dist/index.js",
          "exports": {".": {"import": "./dist/index.js", "require": "./dist/index.cjs"}, "./cli": "./dist/cli.js"},
          "bin": {"example": "./bin/run.js"},
          "scripts": {"postinstall": "do-not-run"}
        }'''
        result = crawl_node_package("package.json", source)
        self.assertEqual(result["name"], "example")
        self.assertEqual(result["moduleType"], "module")
        self.assertEqual(result["entrypoints"], [
            {"field": "main", "path": "dist/index.cjs"},
            {"field": "module", "path": "dist/index.js"},
            {"field": "exports", "key": ".", "path": "./dist/index.js", "condition": "import"},
            {"field": "exports", "key": ".", "path": "./dist/index.cjs", "condition": "require"},
            {"field": "exports", "key": "./cli", "path": "./dist/cli.js"},
            {"field": "bin", "name": "example", "path": "./bin/run.js"},
        ])
        self.assertEqual(result["warnings"], [])

    def test_invalid_manifest(self):
        result = crawl_node_package("package.json", b"{not json}")
        self.assertEqual(result["entrypoints"], [])
        self.assertEqual(result["warnings"], ["package.json: invalid package.json"])


if __name__ == "__main__":
    unittest.main()
