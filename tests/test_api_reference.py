import re
from pathlib import Path
import unittest

from test_api import main_app


class ApiReferenceTests(unittest.TestCase):
    def test_documented_routes_match_openapi(self):
        guide = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        documented = set(re.findall(r"^\| `([A-Z]+) (/[^ ]*?)` \|", guide, re.MULTILINE))
        exposed = {
            (method.upper(), path.rstrip("/") or "/")
            for path, operations in main_app.app.openapi()["paths"].items()
            for method in operations if method in {"get", "post", "put", "patch", "delete"}
        }
        self.assertEqual(documented, exposed)
