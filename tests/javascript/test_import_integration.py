"""End-to-end module references in the shared project report."""

from pathlib import Path
import tempfile
import unittest

from byakugan.cli import render_text
from byakugan.scan import scan_project


class ImportIntegrationTests(unittest.TestCase):
    def test_scanned_modules_link_only_unique_local_targets(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-js-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "main.ts").write_text(
                "import type { Item } from './types.js';\n"
                "import { value } from './lib';\n"
                "export { value } from './lib';\n"
                "import 'external-package';\n",
                encoding="utf-8",
            )
            (root / "src" / "types.ts").write_text("export type Item = string;\n", encoding="utf-8")
            (root / "src" / "lib.js").write_text("export const value = 1;\n", encoding="utf-8")
            report = scan_project(root)

        self.assertEqual(report["summary"]["imports"], 4)
        self.assertEqual(report["summary"]["resolvedImports"], 3)
        self.assertEqual(
            [item["specifier"] for item in report["files"][1]["imports"]],
            ["./types.js", "./lib", "./lib", "external-package"],
        )
        self.assertEqual(
            [(edge["target"], edge["kind"], edge.get("via"))
             for edge in report["projectMap"]["edges"]
             if edge["source"] == "file:src/main.ts"],
            [
                ("file:src/lib.js", "imports", None),
                ("file:src/lib.js", "reexports", None),
                ("file:src/types.ts", "imports", "type"),
            ],
        )
        self.assertIn("Module references (4):", render_text(report))


if __name__ == "__main__":
    unittest.main()
