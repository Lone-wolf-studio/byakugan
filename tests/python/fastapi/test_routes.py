"""Behavior tests for static FastAPI path operation discovery."""

import unittest

from byakugan.python.fastapi import extract_fastapi_routes


class FastAPIRouteCrawlerTests(unittest.TestCase):
    def test_app_and_router_decorators_link_to_local_functions(self):
        source = (
            "raise RuntimeError('project source must not run')\n"
            "from fastapi import FastAPI as API, APIRouter as Router\n"
            "app = API()\n"
            "router = Router(prefix='/v1')\n"
            "@app.get('/health')\n"
            "async def health():\n"
            "    return True\n"
            "@router.post('/items')\n"
            "def create_item():\n"
            "    return None\n"
        )

        result = extract_fastapi_routes("api/main.py", source.encode())
        self.assertEqual(result["warnings"], [])
        self.assertEqual(
            [(route["method"], route["path"], route["handler"], route["ownerKind"])
             for route in result["routes"]],
            [("GET", "/health", "health", "app"),
             ("POST", "/items", "create_item", "router")],
        )
        self.assertEqual(result["routes"][0]["view"], {
            "path": "api/main.py", "name": "health", "line": 6, "kind": "function",
        })
        self.assertEqual(result["routes"][1]["line"], 8)
        self.assertEqual(result["routes"][1]["framework"], "FastAPI")
        # This is the decorator's local path; app.include_router() is a later pass.
        self.assertEqual(result["routes"][1]["path"], "/items")

    def test_module_alias_and_literal_api_route_methods(self):
        source = (
            "import fastapi as fa\n"
            "api = fa.FastAPI()\n"
            "@api.api_route(path='/records', methods=['POST', 'GET', 'GET'])\n"
            "def records():\n"
            "    return []\n"
            "@api.head('/health')\n"
            "def health():\n"
            "    return None\n"
        )

        routes = extract_fastapi_routes("main.py", source.encode())["routes"]
        self.assertEqual(
            [(route["method"], route["path"], route["handler"]) for route in routes],
            [("GET", "/records", "records"),
             ("POST", "/records", "records"),
             ("HEAD", "/health", "health")],
        )
        self.assertEqual([route["line"] for route in routes], [3, 3, 6])

    def test_dynamic_and_unrelated_decorators_do_not_create_routes(self):
        source = (
            "from fastapi import FastAPI\n"
            "from another_package import FastAPI as FakeAPI\n"
            "app = FastAPI()\n"
            "other = FakeAPI()\n"
            "path_value = '/dynamic'\n"
            "methods = ['GET']\n"
            "@app.get(path_value)\n"
            "def dynamic_path(): pass\n"
            "@app.api_route('/dynamic-method', methods=methods)\n"
            "def dynamic_method(): pass\n"
            "@other.get('/wrong-framework')\n"
            "def unrelated(): pass\n"
        )
        self.assertEqual(extract_fastapi_routes("main.py", source.encode())["routes"], [])

        rebound = (
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "app = object()\n"
            "@app.get('/wrong-owner')\n"
            "def endpoint(): pass\n"
        )
        self.assertEqual(extract_fastapi_routes("main.py", rebound.encode())["routes"], [])

    def test_invalid_source_returns_warning_without_routes(self):
        result = extract_fastapi_routes("broken.py", b"def invalid(:\n")
        self.assertEqual(result["routes"], [])
        self.assertTrue(result["warnings"])
        self.assertIn("broken.py:1", result["warnings"][0])

    def test_factory_import_must_precede_instance_creation(self):
        source = (
            "app = FastAPI()\n"
            "from fastapi import FastAPI\n"
            "@app.get('/not-registered')\n"
            "def before_import(): pass\n"
            "api = fa.FastAPI()\n"
            "import fastapi as fa\n"
            "@api.get('/also-not-registered')\n"
            "def before_module_import(): pass\n"
            "from fastapi import FastAPI as API; valid = API()\n"
            "@valid.get('/registered')\n"
            "def after_import(): pass\n"
        )
        routes = extract_fastapi_routes("main.py", source.encode())["routes"]
        self.assertEqual(
            [(route["method"], route["path"], route["handler"]) for route in routes],
            [("GET", "/registered", "after_import")],
        )

    def test_duplicate_paths_and_keyword_expansion_are_not_reported(self):
        source = (
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "@app.get('/one', path='/two')\n"
            "def duplicate_path(): pass\n"
            "@app.get('/one', '/two')\n"
            "def extra_positional(): pass\n"
            "@app.get('/one', **options)\n"
            "def uncertain_options(): pass\n"
            "@app.get('/valid')\n"
            "def valid(): pass\n"
        )
        routes = extract_fastapi_routes("main.py", source.encode())["routes"]
        self.assertEqual(
            [(route["method"], route["path"], route["handler"]) for route in routes],
            [("GET", "/valid", "valid")],
        )


if __name__ == "__main__":
    unittest.main()
