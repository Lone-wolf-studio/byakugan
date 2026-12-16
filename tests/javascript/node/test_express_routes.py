"""Behavior tests for conservative, static Express discovery."""

import unittest

from byakugan.javascript.node.express.routes_crawler import crawl_express_source


class ExpressRouteCrawlerTests(unittest.TestCase):
    def test_esm_app_router_routes_and_local_mount(self):
        source = (
            "throw new Error('source must never run');\n"
            "import express from 'express';\n"
            "import { Router as MakeRouter } from 'express';\n"
            "const app = express();\n"
            "const router = MakeRouter();\n"
            "function list(req, res) {}\n"
            "const create = (req, res) => {};\n"
            "app.get('/health', list);\n"
            "router.post('/users', create);\n"
            "app.use('/api', router);\n"
            "export default router;\n"
        )
        result = crawl_express_source("src/api.js", source.encode())
        self.assertEqual(result["warnings"], [])
        self.assertEqual(
            [(route["method"], route["path"], route["handler"], route["line"], route["ownerKind"])
             for route in result["routes"]],
            [("GET", "/health", "list", 8, "app"), ("POST", "/users", "create", 9, "router")],
        )
        self.assertEqual(result["routes"][0]["view"], {
            "path": "src/api.js", "name": "list", "line": 6, "kind": "function",
        })
        self.assertEqual(result["routes"][1]["view"]["line"], 7)
        self.assertTrue(all(route["framework"] == "Express" and route["kind"] == "route" for route in result["routes"]))
        self.assertEqual(result["mounts"], [{
            "owner": "app", "ownerKind": "app", "target": "router", "path": "/api",
            "line": 10, "targetKind": "router",
        }])
        self.assertEqual(result["exports"], [{
            "name": "default", "owner": "router", "ownerKind": "router", "line": 11,
        }])

    def test_commonjs_constructor_and_export(self):
        source = (
            "const web = require('express');\n"
            "const router = web.Router();\n"
            "const show = async (req, res) => {};\n"
            "router.all('/any', show);\n"
            "module.exports = router;\n"
        )
        result = crawl_express_source("routes.cjs", source)
        self.assertEqual([(route["method"], route["path"]) for route in result["routes"]], [("ALL", "/any")])
        self.assertEqual(result["routes"][0]["view"]["name"], "show")
        self.assertEqual(result["exports"], [{
            "name": "default", "owner": "router", "ownerKind": "router", "line": 5,
        }])

    def test_imported_router_mount_is_candidate_for_project_resolution(self):
        source = (
            "import express from 'express';\n"
            "import apiRouter from './routes.js';\n"
            "const app = express();\n"
            "app.use('/v1', apiRouter);\n"
        )
        result = crawl_express_source("src/app.js", source)
        self.assertEqual(result["mounts"], [{
            "owner": "app", "ownerKind": "app", "target": "apiRouter", "path": "/v1",
            "line": 4, "targetKind": "import", "specifier": "./routes.js", "imported": "default",
        }])

    def test_typescript_annotations_and_named_router_export(self):
        source = (
            "import express, { Router } from 'express';\n"
            "const app: express.Express = express();\n"
            "export const router: Router = Router();\n"
            "const show: Handler = (req: Request, res: Response): void => {};\n"
            "router.get('/items', show);\n"
            "export { router as apiRouter };\n"
        )
        result = crawl_express_source("src/routes.ts", source)
        self.assertEqual([(route["path"], route["handler"]) for route in result["routes"]], [("/items", "show")])
        self.assertEqual(result["routes"][0]["view"]["line"], 4)
        self.assertEqual(result["exports"], [
            {"name": "router", "owner": "router", "ownerKind": "router", "line": 3},
            {"name": "apiRouter", "owner": "router", "ownerKind": "router", "line": 6},
        ])

    def test_unrelated_calls_dynamic_paths_and_reassigned_handlers_do_not_link(self):
        source = (
            "// app.get('/comment', handler)\n"
            "const text = \"app.get('/string', handler)\";\n"
            "const fake = something();\n"
            "fake.get('/fake', handler);\n"
            "const express = require('express');\n"
            "let app = express();\n"
            "let handler = () => {};\n"
            "handler = other;\n"
            "const dynamic = '/dynamic';\n"
            "app.get(dynamic, handler);\n"
            "app.get(`/template`, handler);\n"
            "app.get('/real', handler);\n"
            "app = something();\n"
            "app.get('/stale', handler);\n"
        )
        result = crawl_express_source("app.js", source)
        self.assertEqual([(route["method"], route["path"]) for route in result["routes"]], [("GET", "/real")])
        self.assertNotIn("view", result["routes"][0])

    def test_only_proven_router_mounts(self):
        source = (
            "import express from 'express';\n"
            "const app = express();\n"
            "const router = express.Router();\n"
            "const middleware = () => {};\n"
            "app.use('/api', router);\n"
            "app.use('/unknown', middleware);\n"
            "app.use(prefix, router);\n"
            "app.use('/dynamic', createRouter());\n"
        )
        self.assertEqual([mount["path"] for mount in crawl_express_source("app.js", source)["mounts"]], ["/api"])

    def test_reassigned_imported_router_is_not_mounted(self):
        source = (
            "const express = require('express');\n"
            "const app = express();\n"
            "let router = require('./routes');\n"
            "app.use('/before', router);\n"
            "router = arbitraryMiddleware;\n"
            "app.use('/after', router);\n"
        )
        result = crawl_express_source("app.cjs", source)
        self.assertEqual([mount["path"] for mount in result["mounts"]], ["/before"])

    def test_chained_route_methods_and_pathless_mount(self):
        source = (
            "const express = require('express');\n"
            "const app = express();\n"
            "const router = express.Router();\n"
            "function show(req, res) {}\n"
            "app.route('/items').get(show).post(show);\n"
            "router.route('/nested').delete(show);\n"
            "app.use(router);\n"
        )
        result = crawl_express_source("app.js", source)
        self.assertEqual(
            [(route["path"], route["method"], route["handler"], route["line"]) for route in result["routes"]],
            [("/items", "GET", "show", 5), ("/items", "POST", "show", 5), ("/nested", "DELETE", "show", 6)],
        )
        self.assertTrue(all(route["view"]["line"] == 4 for route in result["routes"]))
        self.assertEqual(result["mounts"], [{
            "owner": "app", "ownerKind": "app", "target": "router", "path": "/",
            "line": 7, "targetKind": "router",
        }])

    def test_chained_dynamic_paths_and_pathless_middleware_are_skipped(self):
        source = (
            "import express from 'express';\n"
            "const app = express();\n"
            "const router = express.Router();\n"
            "const middleware = () => {};\n"
            "app.route(path).get(middleware);\n"
            "app.route(`/dynamic`).post(middleware);\n"
            "app.use(middleware);\n"
            "app.use(app);\n"
            "app.use(router);\n"
        )
        result = crawl_express_source("app.js", source)
        self.assertEqual(result["routes"], [])
        self.assertEqual([(mount["path"], mount["target"]) for mount in result["mounts"]], [("/", "router")])

    def test_named_commonjs_router_exports(self):
        source = (
            "const express = require('express');\n"
            "const router = express.Router();\n"
            "exports.router = router;\n"
            "module.exports.apiRouter = router;\n"
            "module.exports = { router, renamed: router, unrelated: missing };\n"
        )
        result = crawl_express_source("routes.cjs", source)
        self.assertEqual(result["exports"], [
            {"name": "router", "owner": "router", "ownerKind": "router", "line": 3},
            {"name": "apiRouter", "owner": "router", "ownerKind": "router", "line": 4},
            {"name": "router", "owner": "router", "ownerKind": "router", "line": 5},
            {"name": "renamed", "owner": "router", "ownerKind": "router", "line": 5},
        ])


if __name__ == "__main__":
    unittest.main()
