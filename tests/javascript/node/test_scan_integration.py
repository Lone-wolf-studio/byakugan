"""Node and Express findings in the complete scan report."""

import json
from pathlib import Path
import tempfile
import unittest

from byakugan.scan import scan_project


class NodeScanIntegrationTests(unittest.TestCase):
    def test_package_entrypoint_and_imported_router_mount_connect(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-node-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "package.json").write_text(
                json.dumps({"name": "api", "main": "src/app.js", "dependencies": {"express": "4"}}),
                encoding="utf-8",
            )
            (root / "src" / "app.js").write_text(
                "import express from 'express';\n"
                "import apiRouter from './router.js';\n"
                "const app = express();\n"
                "function health(req, res) {}\n"
                "app.get('/health', health);\n"
                "app.use('/api', apiRouter);\n",
                encoding="utf-8",
            )
            (root / "src" / "router.js").write_text(
                "import express from 'express';\n"
                "const router = express.Router();\n"
                "function users(req, res) {}\n"
                "router.get('/users', users);\n"
                "export default router;\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["packages"], 1)
        self.assertEqual(report["summary"]["routes"], 2)
        self.assertEqual(report["summary"]["resolvedViews"], 2)
        self.assertEqual([package["name"] for package in report["packages"]], ["api"])
        edges = report["projectMap"]["edges"]
        self.assertIn(
            {"source": "package:package.json", "target": "file:src/app.js",
             "kind": "entrypoint", "via": "main"}, edges,
        )
        self.assertIn(
            {"source": "express:src/app.js:3:app",
             "target": "express:src/router.js:2:router",
             "kind": "mounts", "via": "/api"}, edges,
        )
        self.assertEqual(
            len([edge for edge in edges if edge["kind"] == "handles"
                 and edge["source"].startswith("route:express:")]), 2,
        )

    def test_imported_file_without_router_export_does_not_mount(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-node-") as directory:
            root = Path(directory)
            (root / "app.js").write_text(
                "import express from 'express';\n"
                "import wrong from './other.js';\n"
                "const app = express();\n"
                "app.use('/api', wrong);\n",
                encoding="utf-8",
            )
            (root / "other.js").write_text("export default function wrong() {}", encoding="utf-8")
            report = scan_project(root)

        self.assertFalse(any(edge["kind"] == "mounts" for edge in report["projectMap"]["edges"]))

    def test_typescript_alias_and_named_router_export_mount(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-node-") as directory:
            root = Path(directory)
            (root / "routes").mkdir()
            (root / "tsconfig.json").write_text(
                '{"compilerOptions":{"paths":{"@api":["routes/api"]}}}',
                encoding="utf-8",
            )
            (root / "app.ts").write_text(
                "import express from 'express';\n"
                "import { router as apiRouter } from '@api';\n"
                "const app = express();\n"
                "app.use('/v2', apiRouter);\n",
                encoding="utf-8",
            )
            (root / "routes" / "api.ts").write_text(
                "import { Router } from 'express';\n"
                "export const router = Router();\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertIn(
            {"source": "express:app.ts:3:app",
             "target": "express:routes/api.ts:2:router",
             "kind": "mounts", "via": "/v2"},
            report["projectMap"]["edges"],
        )

    def test_commonjs_named_router_and_pathless_mount(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-node-") as directory:
            root = Path(directory)
            (root / "app.cjs").write_text(
                "const express = require('express');\n"
                "const {api} = require('./routes');\n"
                "const app = express();\n"
                "function handler(req, res) {}\n"
                "app.route('/health').get(handler);\n"
                "app.use(api);\n",
                encoding="utf-8",
            )
            (root / "routes.cjs").write_text(
                "const express = require('express');\n"
                "const router = express.Router();\n"
                "exports.api = router;\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["routes"], 1)
        self.assertEqual(report["summary"]["resolvedViews"], 1)
        self.assertIn(
            {"source": "express:app.cjs:3:app",
             "target": "express:routes.cjs:2:router",
             "kind": "mounts", "via": "/"},
            report["projectMap"]["edges"],
        )


if __name__ == "__main__":
    unittest.main()
