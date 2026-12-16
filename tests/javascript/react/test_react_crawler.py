"""Behavioral checks for JSX component and React Router discovery."""

import unittest

from byakugan.javascript.react.react_crawler import extract_react


class ReactCrawlerTests(unittest.TestCase):
    def test_fragment_returns_keep_component_and_composition_facts(self):
        result = extract_react("src/App.tsx", """
import { Home } from './Home';
export function App() { return <><Home /></>; }
export const Panel = () => (
  <><Home /></>
);
""")
        self.assertEqual(
            [(item["name"], item["uses"]) for item in result["components"]],
            [("App", ["Home"]), ("Panel", ["Home"])],
        )
        self.assertEqual(
            [(item["name"], item["component"]) for item in result["exports"]],
            [("App", "App"), ("Panel", "Panel")],
        )

    def test_named_and_default_component_exports(self):
        result = extract_react("src/components.tsx", """
export function Header() { return <header />; }
export const Card = () => <article />;
const Home = () => <main />;
const Footer = () => <footer />;
export { Home as Landing, Footer };
export default Home;
""")
        self.assertEqual(result["exports"], [
            {"name": "Header", "component": "Header", "line": 2},
            {"name": "Card", "component": "Card", "line": 3},
            {"name": "Footer", "component": "Footer", "line": 6},
            {"name": "Landing", "component": "Home", "line": 6},
            {"name": "default", "component": "Home", "line": 7},
        ])

    def test_default_function_and_reexports(self):
        result = extract_react("src/Home.jsx", """
import { Remote } from './Remote';
export default function Home() { return <div />; }
export { Remote as Elsewhere } from './Remote';
function Helper() { return 2; }
export { Helper as NotAComponent };
""")
        self.assertEqual(result["exports"], [
            {"name": "default", "component": "Home", "line": 3},
        ])

    def test_components_and_composition(self):
        result = extract_react("src/App.tsx", """
import { Header } from './Header';
export function App(): JSX.Element {
  return <main aria-label="content" {...props}><Header /><Home /></main>;
}
const Home: React.FC = () => <section>Welcome</section>;
const helper = () => 5;
""")
        self.assertEqual([(item["name"], item["line"], item["uses"]) for item in result["components"]], [
            ("App", 3, ["Header", "Home"]),
            ("Home", 6, []),
        ])

    def test_jsx_route_links_unique_local_component(self):
        result = extract_react("src/routes.jsx", """
import { Route as AppRoute, Routes } from 'react-router-dom';
const Home = () => <div />;
const About = () => <div />;
export const App = () => <Routes>
  <AppRoute path="/" element={<Home />} />
  <AppRoute path='/about' element={<About />} />
  <AppRoute path='/component' Component={About} />
</Routes>;
""")
        self.assertEqual([route["path"] for route in result["routes"]], ["/", "/about", "/component"])
        self.assertEqual(result["routes"][0], {
            "path": "/", "method": "VIEW", "handler": "Home", "line": 6,
            "kind": "route", "framework": "React Router",
            "view": {"path": "src/routes.jsx", "name": "Home", "line": 3, "kind": "component"},
        })

    def test_imported_handler_is_left_for_project_resolution(self):
        result = extract_react("src/App.jsx", """
import { Route } from 'react-router-dom';
import { Home as Landing } from './Home';
const App = () => <Route path="/" element={<Landing />} />;
""")
        self.assertEqual(len(result["routes"]), 1)
        self.assertEqual(result["routes"][0]["handler"], "Landing")
        self.assertNotIn("view", result["routes"][0])

    def test_browser_router_object_routes(self):
        result = extract_react("src/router.tsx", """
import { createBrowserRouter as makeRouter } from 'react-router-dom';
function Home() { return <main />; }
const router = makeRouter([
  { path: '/', element: <Home /> },
  { path: '/about', Component: About },
  { path: dynamicPath, element: <Home /> },
  { path: '/dynamic', element: chooseElement() },
]);
""")
        self.assertEqual([(route["path"], route["handler"]) for route in result["routes"]],
                         [("/", "Home"), ("/about", "About")])
        self.assertIn("view", result["routes"][0])
        self.assertNotIn("view", result["routes"][1])

    def test_ignores_unproven_or_dynamic_routes_and_comment_text(self):
        result = extract_react("src/other.jsx", """
// <Route path='/comment' element={<Wrong />} />
const example = "<Route path='/string' element={<Wrong />} />";
const Route = () => <div />;
const Test = () => <Route path='/unrelated' element={<Wrong />} />;
import { Route as RouterRoute } from 'react-router-dom';
const App = () => <RouterRoute path={getPath()} element={<Home />} />;
const Other = () => <RouterRoute path={`/template`} element={<Home />} />;
""")
        self.assertEqual(result["routes"], [])

    def test_duplicate_local_name_has_no_view(self):
        result = extract_react("src/dup.jsx", """
import { Route } from 'react-router-dom';
function Home() { return <div />; }
const Home = () => <span />;
const App = () => <Route path='/' element={<Home />} />;
""")
        self.assertEqual(len(result["routes"]), 1)
        self.assertNotIn("view", result["routes"][0])


if __name__ == "__main__":
    unittest.main()
