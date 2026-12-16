"""Tests for conservative tsconfig path resolution."""

import unittest

from byakugan.javascript.typescript.tsconfig_crawler import (
    local_extends_paths,
    parse_tsconfig,
    resolve_tsconfig_alias,
)


class TSConfigTests(unittest.TestCase):
    def test_jsonc_aliases_and_base_url_resolve_one_local_source(self):
        config = parse_tsconfig(
            "tsconfig.json",
            b'''{
              // Alias paths may have trailing commas.
              "compilerOptions": {
                "baseUrl": ".",
                "paths": {"@app/*": ["src/*",],},
              },
              "reference": "https://example.test/inside-a-string"
            }''',
        )
        known = {"src/main.ts", "src/util.tsx"}
        self.assertEqual(
            resolve_tsconfig_alias("src/main.ts", "@app/util", known, [config]),
            "src/util.tsx",
        )
        self.assertIsNone(
            resolve_tsconfig_alias("src/main.ts", "@app/missing", known, [config])
        )

    def test_nearest_config_and_ambiguous_targets(self):
        root = parse_tsconfig(
            "tsconfig.json",
            b'{"compilerOptions":{"paths":{"@/*":["src/*"]}}}',
        )
        nested = parse_tsconfig(
            "packages/app/tsconfig.json",
            b'{"compilerOptions":{"paths":{"@/*":["src/*"]}}}',
        )
        known = {"src/page.ts", "packages/app/src/page.tsx"}
        self.assertEqual(
            resolve_tsconfig_alias(
                "packages/app/main.ts", "@/page", known, [root, nested]
            ),
            "packages/app/src/page.tsx",
        )
        self.assertEqual(
            resolve_tsconfig_alias("main.ts", "@/page", known, [root, nested]),
            "src/page.ts",
        )
        ambiguous = parse_tsconfig(
            "tsconfig.json",
            b'{"compilerOptions":{"paths":{"@page":["src/page","other/page"]}}}',
        )
        self.assertIsNone(
            resolve_tsconfig_alias(
                "main.ts", "@page", {"src/page.ts", "other/page.tsx"}, [ambiguous]
            )
        )

    def test_untrusted_paths_and_malformed_config_do_not_resolve(self):
        config = parse_tsconfig(
            "tsconfig.json",
            b'{"compilerOptions":{"paths":{"@outside":["../secret/*"]}}}',
        )
        self.assertIsNone(
            resolve_tsconfig_alias("src/main.ts", "@outside/file", {"secret/file.ts"}, [config])
        )
        with self.assertRaises(ValueError):
            parse_tsconfig("tsconfig.json", b'{"compilerOptions":')

    def test_extends_chain_keeps_alias_paths_at_defining_config(self):
        base = parse_tsconfig(
            "configs/base.json",
            b'{"compilerOptions":{"paths":{"@/*":["../src/*"]}}}',
        )
        middle = parse_tsconfig("configs/intermediate.json", b'{"extends":"./base"}')
        app = parse_tsconfig(
            "packages/app/tsconfig.json",
            b'{"extends":"../../configs/intermediate.json","compilerOptions":{"baseUrl":"./lib"}}',
        )
        known = {"src/item.ts", "packages/app/lib/item.ts"}
        self.assertEqual(
            resolve_tsconfig_alias("packages/app/main.ts", "@/item", known, [app, base, middle]),
            "src/item.ts",
        )
        self.assertEqual(
            resolve_tsconfig_alias("packages/app/main.ts", "item", known, [app, base, middle]),
            "packages/app/lib/item.ts",
        )

    def test_child_paths_replace_parent_paths_and_use_inherited_base_url(self):
        base = parse_tsconfig(
            "configs/base.json",
            b'{"compilerOptions":{"baseUrl":"../src","paths":{"@/*":["*"]}}}',
        )
        app = parse_tsconfig(
            "packages/app/tsconfig.json",
            b'{"extends":"../../configs/base.json","compilerOptions":{"paths":{"#/*":["*"]}}}',
        )
        known = {"src/item.ts"}
        self.assertEqual(
            resolve_tsconfig_alias("packages/app/main.ts", "#/item", known, [base, app]),
            "src/item.ts",
        )
        self.assertIsNone(
            resolve_tsconfig_alias("packages/app/main.ts", "@/item", known, [base, app])
        )

    def test_extends_array_uses_later_parent_and_ignores_base_as_primary_config(self):
        first = parse_tsconfig(
            "configs/first.json", b'{"compilerOptions":{"paths":{"@/*":["../one/*"]}}}',
        )
        second = parse_tsconfig(
            "configs/second.json", b'{"compilerOptions":{"paths":{"@/*":["../two/*"]}}}',
        )
        root = parse_tsconfig(
            "tsconfig.json", b'{"extends":["./configs/first.json","./configs/second.json"]}',
        )
        known = {"one/page.ts", "two/page.ts"}
        self.assertEqual(
            resolve_tsconfig_alias("main.ts", "@/page", known, [first, root, second]),
            "two/page.ts",
        )
        self.assertIsNone(resolve_tsconfig_alias("main.ts", "@/page", known, [first, second]))

    def test_unresolved_and_cyclic_extends_are_not_guessed(self):
        missing = parse_tsconfig(
            "tsconfig.json", b'{"extends":"./missing.json","compilerOptions":{"paths":{"@/*":["src/*"]}}}',
        )
        known = {"src/page.ts"}
        self.assertIsNone(resolve_tsconfig_alias("main.ts", "@/page", known, [missing]))
        root = parse_tsconfig("tsconfig.json", b'{"extends":"./base.json"}')
        base = parse_tsconfig(
            "base.json", b'{"extends":"./tsconfig.json","compilerOptions":{"paths":{"@/*":["src/*"]}}}',
        )
        self.assertIsNone(resolve_tsconfig_alias("main.ts", "@/page", known, [root, base]))

    def test_plain_bare_specifier_needs_explicit_base_url(self):
        config = parse_tsconfig("tsconfig.json", b'{"compilerOptions":{}}')
        self.assertIsNone(resolve_tsconfig_alias("main.ts", "src/page", {"src/page.ts"}, [config]))

    def test_js_and_ts_prefer_their_own_config(self):
        tsconfig = parse_tsconfig(
            "tsconfig.json", b'{"compilerOptions":{"paths":{"@/*":["ts/*"]}}}',
        )
        jsconfig = parse_tsconfig(
            "jsconfig.json", b'{"compilerOptions":{"paths":{"@/*":["js/*"]}}}',
        )
        known = {"ts/page.ts", "js/page.jsx"}
        self.assertEqual(
            resolve_tsconfig_alias("main.ts", "@/page", known, [jsconfig, tsconfig]),
            "ts/page.ts",
        )
        self.assertEqual(
            resolve_tsconfig_alias("main.jsx", "@/page", known, [tsconfig, jsconfig]),
            "js/page.jsx",
        )

    def test_local_extends_paths_only_reports_unique_definite_files(self):
        config = parse_tsconfig(
            "packages/app/tsconfig.json",
            b'{"extends":["../../configs/base","../../configs/base.json",'
            b'"../../configs/ambiguous","@tsconfig/node20/tsconfig.json"]}',
        )
        available = {
            "configs/base.json", "configs/ambiguous.json",
            "configs/ambiguous/tsconfig.json", "node_modules/@tsconfig/node20/tsconfig.json",
        }
        self.assertEqual(local_extends_paths(config, available), ["configs/base.json"])


if __name__ == "__main__":
    unittest.main()
