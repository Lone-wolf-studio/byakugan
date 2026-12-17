"""Behavior checks for static Spring MVC route discovery."""

import unittest

from byakugan.java.frameworks.springboot.routes_crawler import crawl_springboot_source


class SpringRoutesTests(unittest.TestCase):
    def test_class_prefix_method_routes_and_multiple_literal_paths(self):
        source = (
            "import org.springframework.web.bind.annotation.*;\n"
            "@RestController\n"
            "@RequestMapping(path = {\"/api\", \"/v1\"})\n"
            "public class UsersController {\n"
            "  @GetMapping(value = {\"/users\", \"/people\"})\n"
            "  public java.util.List<String> list() { return null; }\n"
            "  @PostMapping\n"
            "  public void create() {}\n"
            "}\n"
        )
        result = crawl_springboot_source("src/UsersController.java", source)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["controllers"], [{"name": "UsersController", "line": 4}])
        self.assertEqual(
            [(route["method"], route["path"], route["handler"], route["line"])
             for route in result["routes"]],
            [
                ("GET", "/api/users", "UsersController.list", 5),
                ("GET", "/api/people", "UsersController.list", 5),
                ("GET", "/v1/users", "UsersController.list", 5),
                ("GET", "/v1/people", "UsersController.list", 5),
                ("POST", "/api", "UsersController.create", 7),
                ("POST", "/v1", "UsersController.create", 7),
            ],
        )
        self.assertEqual(result["routes"][0]["view"], {
            "path": "src/UsersController.java", "name": "list", "line": 6,
            "kind": "method", "class": "UsersController",
        })

    def test_request_mapping_method_array_and_class_restriction(self):
        result = crawl_springboot_source("Api.java", """
@Controller
@RequestMapping(path = "/locked", method = RequestMethod.GET)
class Api {
  @PostMapping("/no") void blocked() {}
  @RequestMapping(path = "/yes") void allowed() {}
  @RequestMapping(path = "/both", method = {RequestMethod.GET, RequestMethod.POST})
  void constrained() {}
}
""")
        self.assertEqual(
            [(route["method"], route["path"]) for route in result["routes"]],
            [("GET", "/locked/yes"), ("GET", "/locked/both")],
        )

    def test_only_controller_method_annotations_with_literal_paths(self):
        result = crawl_springboot_source("Demo.java", """
// @RestController class Comment { @GetMapping("/comment") void show() {} }
class Unrelated { @GetMapping("/not-controller") void skip() {} }
@RestController
class Real {
  String text = "@GetMapping('/string')";
  @GetMapping(path = dynamicPath) void dynamic() {}
  @RequestMapping(path = "/uncertain", method = chooseMethod()) void uncertain() {}
  @GetMapping("/ok")
  public <T> java.util.List<T> good(@RequestParam String query) { return null; }
}
""")
        self.assertEqual([controller["name"] for controller in result["controllers"]], ["Real"])
        self.assertEqual(
            [(route["method"], route["path"], route["view"]["name"])
             for route in result["routes"]],
            [("GET", "/ok", "good")],
        )

    def test_annotated_field_initializer_is_not_a_route(self):
        result = crawl_springboot_source("Demo.java", """
@RestController class Demo {
  @GetMapping("/not-a-route") Object field = new Builder();
  @GetMapping("/real") void real() {}
}
""")
        self.assertEqual(
            [(route["path"], route["handler"]) for route in result["routes"]],
            [("/real", "Demo.real")],
        )

    def test_literal_trailing_slash_is_preserved(self):
        result = crawl_springboot_source("Demo.java", """
@RestController @RequestMapping("/api") class Demo {
  @GetMapping("/") String root() { return "ok"; }
  @GetMapping("/items/") String items() { return "ok"; }
}
""")
        self.assertEqual([route["path"] for route in result["routes"]], ["/api/", "/api/items/"])

    def test_controller_annotation_does_not_leak_past_interface(self):
        result = crawl_springboot_source("Demo.java", """
@RestController interface Api {}
class Plain { @GetMapping("/wrong") void show() {} }
""")
        self.assertEqual(result["controllers"], [])
        self.assertEqual(result["routes"], [])

    def test_qualified_annotations_and_default_root_path(self):
        result = crawl_springboot_source("Health.java", """
@org.springframework.web.bind.annotation.RestController
public class
Health {
  @org.springframework.web.bind.annotation.GetMapping
  String status() { return "ok"; }
}
""")
        self.assertEqual(result["controllers"], [{"name": "Health", "line": 3}])
        self.assertEqual([(route["method"], route["path"]) for route in result["routes"]],
                         [("GET", "/")])

    def test_explicit_foreign_annotations_do_not_create_spring_routes(self):
        result = crawl_springboot_source("Fake.java", """
import com.acme.RestController;
import com.acme.GetMapping;
@RestController
class Fake { @GetMapping("/wrong") String show() { return "x"; } }
@org.springframework.web.bind.annotation.RestController
class Real {
  @GetMapping("/also-wrong") String wrong() { return "x"; }
  @org.springframework.web.bind.annotation.GetMapping("/right")
  String right() { return "x"; }
}
""")
        self.assertEqual(result["controllers"], [{"name": "Real", "line": 7}])
        self.assertEqual(
            [(route["path"], route["handler"]) for route in result["routes"]],
            [("/right", "Real.right")],
        )

    def test_foreign_request_mapping_is_not_a_spring_prefix(self):
        result = crawl_springboot_source("Real.java", """
import com.acme.RequestMapping;
@RestController
@RequestMapping("/foreign")
class Real {
  @GetMapping("/actual") String show() { return "x"; }
}
""")
        self.assertEqual([route["path"] for route in result["routes"]], ["/actual"])


if __name__ == "__main__":
    unittest.main()
