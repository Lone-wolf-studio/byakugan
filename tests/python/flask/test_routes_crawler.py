"""Behavior tests for static Flask route discovery."""

import unittest

from byakugan.python.flask import extract_flask_routes


class FlaskRouteCrawlerTests(unittest.TestCase):
    def test_app_and_blueprint_decorators_with_literal_methods(self):
        source = (
            "from flask import Flask as F, Blueprint as B\n"
            "app = F(__name__)\n"
            "bp = B('books', __name__, url_prefix='/api')\n"
            "@app.route('/', methods=['GET', 'POST'])\n"
            "def index():\n"
            "    pass\n"
            "@bp.get('/books')\n"
            "async def books():\n"
            "    pass\n"
        )
        result = extract_flask_routes("api.py", source.encode())
        self.assertEqual(result["warnings"], [])
        self.assertEqual(
            [(route["path"], route["method"], route["line"], route["ownerKind"])
             for route in result["routes"]],
            [("/", "GET", 4, "app"), ("/", "POST", 4, "app"),
             ("/books", "GET", 7, "blueprint")],
        )
        self.assertEqual(result["routes"][0]["view"], {
            "path": "api.py", "name": "index", "line": 5, "kind": "function",
        })
        self.assertEqual(result["routes"][2]["view"], {
            "path": "api.py", "name": "books", "line": 8, "kind": "function",
        })
        self.assertTrue(all(route["framework"] == "Flask" for route in result["routes"]))
        self.assertEqual(result["routes"][2]["path"], "/books")

    def test_module_alias_and_app_factory_are_found_without_running_source(self):
        source = (
            "raise RuntimeError('project source must not run')\n"
            "import flask as web\n"
            "def create_app():\n"
            "    app = web.Flask(__name__)\n"
            "    @app.post('/items')\n"
            "    def create():\n"
            "        return None\n"
            "    @app.route(rule='/status', methods=('HEAD', 'GET'))\n"
            "    async def status():\n"
            "        return None\n"
            "    return app\n"
        )
        routes = extract_flask_routes("service/factory.py", source.encode())["routes"]
        self.assertEqual(
            [(route["path"], route["method"], route["handler"]) for route in routes],
            [("/items", "POST", "create"), ("/status", "GET", "status"),
             ("/status", "HEAD", "status")],
        )
        self.assertEqual(routes[0]["view"]["line"], 6)
        self.assertEqual(routes[1]["view"]["line"], 9)

    def test_unrelated_or_dynamic_decorators_are_not_routes(self):
        source = (
            "from other import Flask\n"
            "fake = Flask(__name__)\n"
            "@fake.route('/fake')\n"
            "def fake_view(): pass\n"
            "from flask import Flask as F\n"
            "app = F(__name__)\n"
            "path = '/dynamic'\n"
            "methods = ['GET']\n"
            "@app.route(path)\n"
            "def dynamic_path(): pass\n"
            "@app.route('/dynamic-method', methods=methods)\n"
            "def dynamic_method(): pass\n"
            "@app.route('/dynamic-options', **options)\n"
            "def dynamic_options(): pass\n"
            "@app.get('/contradictory', methods=['POST'])\n"
            "def contradictory(): pass\n"
            "def local_shadow():\n"
            "    @app.get('/unbound')\n"
            "    def unbound(): pass\n"
            "    app = object()\n"
            "app = object()\n"
            "@app.route('/stale')\n"
            "def stale(): pass\n"
        )
        self.assertEqual(extract_flask_routes("app.py", source.encode())["routes"], [])

    def test_route_defaults_to_get_and_bad_syntax_reports_warning(self):
        source = (
            "from flask import Flask\n"
            "app = Flask(__name__)\n"
            "@app.route('/health')\n"
            "def health(): pass\n"
        )
        result = extract_flask_routes("app.py", source.encode())
        self.assertEqual(
            [(route["method"], route["path"], route["line"]) for route in result["routes"]],
            [("GET", "/health", 3)],
        )
        bad = extract_flask_routes("broken.py", b"def broken(:\n")
        self.assertEqual(bad["routes"], [])
        self.assertIn("broken.py:1", bad["warnings"][0])


if __name__ == "__main__":
    unittest.main()
