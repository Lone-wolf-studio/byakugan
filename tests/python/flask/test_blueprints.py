"""Behavior tests for Flask app and Blueprint relationships."""

import unittest

from byakugan.project_map import ProjectMap
from byakugan.python.flask.blueprints_crawler import add_flask_blueprint_connections
from byakugan.python.flask.routes_crawler import extract_flask_routes
from byakugan.python.project_map import add_python_web_routes_to_map


def build_map(sources):
    files = []
    for path, source in sorted(sources.items()):
        findings = extract_flask_routes(path, source)
        entry = {"path": path, "language": "Python"}
        if findings["routes"]:
            entry["routes"] = findings["routes"]
        files.append(entry)
    project_map = ProjectMap()
    for file in files:
        path = file["path"]
        project_map.add_node(f"file:{path}", "file", path, path, language="Python")
    add_python_web_routes_to_map(project_map, files)
    count = add_flask_blueprint_connections(project_map, files, sources)
    return project_map.as_dict(), count


class FlaskBlueprintTests(unittest.TestCase):
    def test_local_blueprint_declares_route_and_mount_override(self):
        source = (
            "from flask import Flask, Blueprint\n"
            "app = Flask(__name__)\n"
            "bp = Blueprint('books', __name__, url_prefix='/default')\n"
            "@bp.get('/books')\n"
            "def list_books(): return []\n"
            "app.register_blueprint(bp, url_prefix='/api')\n"
        )
        result, count = build_map({"main.py": source.encode()})
        nodes = {node["id"]: node for node in result["nodes"]}
        edges = result["edges"]
        app = "flask:app:main.py:2:app"
        blueprint = "flask:blueprint:main.py:3:bp"
        self.assertEqual(count, 2)
        self.assertEqual(nodes[app]["kind"], "app")
        self.assertEqual(nodes[blueprint]["kind"], "blueprint")
        self.assertIn({"source": "file:main.py", "target": blueprint, "kind": "contains"}, edges)
        self.assertIn({
            "source": blueprint, "target": "route:flask:main.py:0", "kind": "declares",
        }, edges)
        self.assertIn({
            "source": app, "target": blueprint, "kind": "mounts", "via": "prefix=/api",
        }, edges)
        self.assertEqual(
            next(route for route in result["nodes"] if route["kind"] == "route")["label"],
            "Flask GET /books",
        )

    def test_imported_blueprint_and_app_factory_use_default_prefix(self):
        sources = {
            "api/routes.py": (
                "from flask import Blueprint\n"
                "bp = Blueprint('api', __name__, url_prefix='/v1')\n"
                "@bp.get('/items')\n"
                "def items(): return []\n"
            ).encode(),
            "app.py": (
                "from flask import Flask\n"
                "def create_app():\n"
                "    from api.routes import bp as api_bp\n"
                "    app = Flask(__name__)\n"
                "    @app.get('/health')\n"
                "    def health(): return 'ok'\n"
                "    app.register_blueprint(api_bp)\n"
                "    return app\n"
            ).encode(),
        }
        result, count = build_map(sources)
        self.assertEqual(count, 3)
        self.assertIn({
            "source": "flask:app:app.py:4:app",
            "target": "route:flask:app.py:0",
            "kind": "declares",
        }, result["edges"])
        self.assertIn({
            "source": "flask:app:app.py:4:app",
            "target": "flask:blueprint:api/routes.py:2:bp",
            "kind": "mounts",
            "via": "prefix=/v1",
        }, result["edges"])

    def test_multiple_mounts_and_dynamic_prefix_do_not_guess_effective_url(self):
        source = (
            "from flask import Flask, Blueprint\n"
            "app = Flask(__name__)\n"
            "bp = Blueprint('api', __name__)\n"
            "@bp.get('/items')\n"
            "def items(): return []\n"
            "app.register_blueprint(bp, url_prefix='/v1')\n"
            "app.register_blueprint(bp, url_prefix='/v2')\n"
            "prefix = get_prefix()\n"
            "app.register_blueprint(bp, url_prefix=prefix)\n"
            "app.register_blueprint(get_blueprint(), url_prefix='/unknown')\n"
        )
        result, count = build_map({"main.py": source.encode()})
        mounts = [edge for edge in result["edges"] if edge["kind"] == "mounts"]
        self.assertEqual(count, 4)
        self.assertEqual({edge.get("via") for edge in mounts}, {
            "prefix=/v1", "prefix=/v2", None,
        })
        self.assertTrue(all(edge["target"] == "flask:blueprint:main.py:3:bp" for edge in mounts))
        self.assertFalse(any("/v1/items" in node["label"] for node in result["nodes"]))

    def test_ambiguous_imported_blueprint_stays_unlinked(self):
        sources = {
            "service_a/api/routes.py": (
                "from flask import Blueprint\n"
                "bp = Blueprint('a', __name__)\n"
            ).encode(),
            "service_b/api/routes.py": (
                "from flask import Blueprint\n"
                "bp = Blueprint('b', __name__)\n"
            ).encode(),
            "app.py": (
                "from flask import Flask\n"
                "from api.routes import bp\n"
                "app = Flask(__name__)\n"
                "app.register_blueprint(bp)\n"
            ).encode(),
        }
        result, count = build_map(sources)
        self.assertEqual(count, 0)
        self.assertFalse(any(edge["kind"] == "mounts" for edge in result["edges"]))

    def test_reassigned_export_is_not_treated_as_a_blueprint(self):
        sources = {
            "api/routes.py": (
                "from flask import Blueprint\n"
                "bp = Blueprint('api', __name__)\n"
                "bp = get_other_object()\n"
            ).encode(),
            "app.py": (
                "from flask import Flask\n"
                "from api.routes import bp\n"
                "app = Flask(__name__)\n"
                "app.register_blueprint(bp)\n"
            ).encode(),
        }
        result, count = build_map(sources)
        self.assertEqual(count, 0)
        self.assertFalse(any(edge["kind"] == "mounts" for edge in result["edges"]))

    def test_duplicate_or_unpacked_blueprint_arguments_are_not_mounts(self):
        source = (
            "from flask import Flask, Blueprint\n"
            "app = Flask(__name__)\n"
            "bp = Blueprint('api', __name__)\n"
            "app.register_blueprint(bp, blueprint=other)\n"
            "app.register_blueprint(bp, **options)\n"
            "app.register_blueprint(blueprint=bp, **options)\n"
        )
        result, count = build_map({"main.py": source.encode()})
        self.assertEqual(count, 0)
        self.assertFalse(any(edge["kind"] == "mounts" for edge in result["edges"]))


if __name__ == "__main__":
    unittest.main()
