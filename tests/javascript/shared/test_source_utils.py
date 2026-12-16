import unittest

from byakugan.javascript.shared.imports_crawler import extract_imports
from byakugan.javascript.shared.module_resolver import resolve_local_module, resolve_source_stem
from byakugan.javascript.shared.tokens import tokenize


class TokenizerTests(unittest.TestCase):
    def test_comments_regexes_and_templates_do_not_become_static_imports(self):
        source = (
            b"// import './comment'\n"
            b"/* require('./block') */\n"
            b"const pattern = /import './regex'/;\n"
            b"const display = `import './template' ${`nested`}`;\n"
            b"import './real';\n"
        )
        self.assertEqual(
            [(fact["specifier"], fact["line"]) for fact in extract_imports("src/app.js", source)],
            [("./real", 5)],
        )
        self.assertIn("template", {token.kind for token in tokenize(source)})

    def test_static_string_decoding_and_invalid_literals(self):
        tokens = tokenize("const path = '/users\\x2f:id';\nconst bad = './oops\n")
        self.assertIn("/users/:id", [token.value for token in tokens if token.kind == "string"])
        self.assertIn("invalid", [token.kind for token in tokens])
        self.assertEqual(2, [token.line for token in tokens if token.value == "bad"][0])


class ImportCrawlerTests(unittest.TestCase):
    def test_esm_typescript_reexports_and_commonjs_bindings(self):
        source = """import Default, {Thing as Alias, type Shape} from './entry'
import type {Only} from './types'
export {value} from './other'
export type {TypeName} from './types'
import './setup'
const util = require('./util')
const {read: loader} = require('./reader')
"""
        facts = extract_imports("src/main.ts", source)
        self.assertEqual(
            [(fact["kind"], fact["specifier"], fact["typeOnly"]) for fact in facts],
            [
                ("import", "./entry", False),
                ("import", "./types", True),
                ("export-from", "./other", False),
                ("export-from", "./types", True),
                ("side-effect", "./setup", False),
                ("require", "./util", False),
                ("require", "./reader", False),
            ],
        )
        self.assertEqual(
            facts[0]["bindings"],
            [
                {"local": "Default", "imported": "default", "typeOnly": False},
                {"local": "Alias", "imported": "Thing", "typeOnly": False},
                {"local": "Shape", "imported": "Shape", "typeOnly": True},
            ],
        )
        self.assertEqual(facts[5]["bindings"], [{"local": "util", "imported": "*", "typeOnly": False}])
        self.assertEqual(facts[6]["bindings"], [{"local": "loader", "imported": "read", "typeOnly": False}])

    def test_only_literal_dynamic_imports_are_reported(self):
        facts = extract_imports(
            "src/main.js",
            "import('./literal'); import(`./${name}`); import(name); require('./a' + suffix);",
        )
        self.assertEqual([(fact["kind"], fact["specifier"]) for fact in facts], [("dynamic-import", "./literal")])

    def test_named_and_star_reexports_keep_export_bindings(self):
        facts = extract_imports(
            "src/index.ts",
            "export { default as Home, Card } from './components';\n"
            "export * from './more';\n",
        )
        self.assertEqual(facts[0]["bindings"], [
            {"local": "Home", "imported": "default", "typeOnly": False},
            {"local": "Card", "imported": "Card", "typeOnly": False},
        ])
        self.assertEqual(facts[1]["bindings"], [
            {"local": "*", "imported": "*", "typeOnly": False},
        ])

    def test_named_import_called_type_is_still_a_value(self):
        fact = extract_imports("src/main.ts", "import {type as value} from './module'")[0]
        self.assertFalse(fact["typeOnly"])
        self.assertEqual(fact["bindings"], [{"local": "value", "imported": "type", "typeOnly": False}])


class ModuleResolverTests(unittest.TestCase):
    def test_relative_and_typescript_output_resolution(self):
        paths = {"src/main.ts", "src/util.ts", "src/views/index.tsx", "src/esm.mts", "src/cjs.cts"}
        self.assertEqual("src/util.ts", resolve_local_module("src/main.ts", "./util", paths))
        self.assertEqual("src/util.ts", resolve_local_module("src/main.ts", "./util.js", paths))
        self.assertEqual("src/views/index.tsx", resolve_local_module("src/main.ts", "./views", paths))
        self.assertEqual("src/esm.mts", resolve_local_module("src/main.ts", "./esm.mjs", paths))
        self.assertEqual("src/cjs.cts", resolve_local_module("src/main.ts", "./cjs.cjs", paths))
        self.assertEqual("src/util.ts", resolve_source_stem("src/util", paths))

    def test_ambiguous_external_and_escaping_paths_are_unresolved(self):
        paths = {"src/main.js", "src/view.js", "src/view.ts", "src/widget.js", "src/widget/index.js"}
        self.assertIsNone(resolve_local_module("src/main.js", "./view", paths))
        self.assertIsNone(resolve_local_module("src/main.js", "./widget", paths))
        self.assertIsNone(resolve_local_module("src/main.js", "react", paths))
        self.assertIsNone(resolve_local_module("src/main.js", "../../outside", paths))
        self.assertIsNone(resolve_local_module("src/main.js", "./asset.css", paths))

    def test_explicit_runtime_file_wins_over_typescript_output(self):
        paths = {"src/main.ts", "src/module.js", "src/module.ts"}
        self.assertEqual("src/module.js", resolve_local_module("src/main.ts", "./module.js", paths))


if __name__ == "__main__":
    unittest.main()
