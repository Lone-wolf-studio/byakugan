"""TypeScript aliases should connect the same project map as relative imports."""

from pathlib import Path
import tempfile
import unittest

from byakugan.scan import scan_project


class TypeScriptAliasScanTests(unittest.TestCase):
    def test_tsconfig_aliases_link_scanned_sources(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-ts-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "tsconfig.json").write_text(
                '{"compilerOptions":{"baseUrl":".","paths":{"@app/*":["src/*"]}}}',
                encoding="utf-8",
            )
            (root / "src" / "main.ts").write_text(
                "import type { User } from '@app/user';\n",
                encoding="utf-8",
            )
            (root / "src" / "user.ts").write_text(
                "export type User = { name: string };\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["imports"], 1)
        self.assertEqual(report["summary"]["resolvedImports"], 1)
        self.assertIn(
            {"source": "file:src/main.ts", "target": "file:src/user.ts",
             "kind": "imports", "via": "type"},
            report["projectMap"]["edges"],
        )

    def test_invalid_config_warns_and_leaves_alias_unlinked(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-ts-") as directory:
            root = Path(directory)
            (root / "tsconfig.json").write_text("{broken", encoding="utf-8")
            (root / "main.ts").write_text("import { x } from '@/x';", encoding="utf-8")
            (root / "x.ts").write_text("export const x = 1;", encoding="utf-8")
            report = scan_project(root)

        self.assertEqual(report["summary"]["resolvedImports"], 0)
        self.assertTrue(any("tsconfig.json" in item for item in report["warnings"]))

    def test_scanner_loads_local_extends_chain(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-ts-") as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "src").mkdir()
            (root / "tsconfig.json").write_text(
                '{"extends":"./config/base.json"}', encoding="utf-8",
            )
            (root / "config" / "base.json").write_text(
                '{"compilerOptions":{"paths":{"@app/*":["../src/*"]}}}',
                encoding="utf-8",
            )
            (root / "src" / "main.ts").write_text(
                "import { value } from '@app/value';", encoding="utf-8",
            )
            (root / "src" / "value.ts").write_text(
                "export const value = 1;", encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["resolvedImports"], 1)
        self.assertEqual(report["warnings"], [])

    def test_jsconfig_alias_links_javascript_import(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-jsconfig-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "jsconfig.json").write_text(
                '{"compilerOptions":{"paths":{"@/*":["src/*"]}}}',
                encoding="utf-8",
            )
            (root / "src" / "main.jsx").write_text(
                "import { Card } from '@/Card';", encoding="utf-8",
            )
            (root / "src" / "Card.jsx").write_text(
                "export const Card = () => <div />;", encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["resolvedImports"], 1)


if __name__ == "__main__":
    unittest.main()
