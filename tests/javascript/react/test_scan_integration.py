"""React declarations, composition, and routes in the project map."""

import json
from pathlib import Path
import tempfile
import unittest

from byakugan.scan import scan_project


class ReactScanIntegrationTests(unittest.TestCase):
    def test_imported_components_connect_to_composition_and_route(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-react-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "package.json").write_text(
                json.dumps({"dependencies": {"react": "18", "react-router-dom": "6"}}),
                encoding="utf-8",
            )
            (root / "src" / "Home.jsx").write_text(
                "export default function Home() { return <div />; }\n", encoding="utf-8",
            )
            (root / "src" / "Header.jsx").write_text(
                "export function Header() { return <header />; }\n", encoding="utf-8",
            )
            (root / "src" / "App.jsx").write_text(
                "import { Route } from 'react-router-dom';\n"
                "import Home from './Home';\n"
                "import { Header } from './Header';\n"
                "export function App() { return <main><Header /><Route path='/' element={<Home />} /></main>; }\n",
                encoding="utf-8",
            )
            report = scan_project(root)

        self.assertEqual(report["summary"]["routes"], 1)
        self.assertEqual(report["summary"]["resolvedViews"], 1)
        self.assertIn("React Router", {item["name"] for item in report["summary"]["frameworks"]})
        route = next(
            route for file in report["files"] for route in file.get("routes", [])
            if route["framework"] == "React Router"
        )
        self.assertEqual(route["view"]["path"], "src/Home.jsx")
        edges = report["projectMap"]["edges"]
        self.assertIn(
            {"source": "component:src/App.jsx:4:App",
             "target": "component:src/Header.jsx:1:Header", "kind": "renders"},
            edges,
        )
        self.assertIn(
            {"source": "route:react:src/App.jsx:0",
             "target": "component:src/Home.jsx:1:Home", "kind": "handles"},
            edges,
        )

    def test_barrel_reexports_forward_component_links(self):
        with tempfile.TemporaryDirectory(prefix="byakugan-react-") as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "Home.jsx").write_text(
                "export default function Home() { return <main />; }",
                encoding="utf-8",
            )
            (root / "src" / "Header.jsx").write_text(
                "export function Header() { return <header />; }",
                encoding="utf-8",
            )
            (root / "src" / "index.js").write_text(
                "export { default as Home } from './Home';\n"
                "export * from './Header';\n",
                encoding="utf-8",
            )
            (root / "src" / "App.jsx").write_text(
                "import { Route } from 'react-router-dom';\n"
                "import { Home, Header } from './index';\n"
                "export function App() { return <main><Header /><Route path='/' element={<Home />} /></main>; }",
                encoding="utf-8",
            )
            report = scan_project(root)

        edges = report["projectMap"]["edges"]
        self.assertEqual(report["summary"]["resolvedViews"], 1)
        self.assertIn(
            {"source": "component:src/App.jsx:3:App",
             "target": "component:src/Header.jsx:1:Header", "kind": "renders"}, edges,
        )
        self.assertIn(
            {"source": "route:react:src/App.jsx:0",
             "target": "component:src/Home.jsx:1:Home", "kind": "handles"}, edges,
        )


if __name__ == "__main__":
    unittest.main()
