import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/paper-figure-workflow/scripts"))
try:
    api = importlib.import_module("paperfigure.io")
except ImportError:
    api = None


class BoundaryTests(unittest.TestCase):
    def need_api(self):
        self.assertIsNotNone(api, "公共产物/路径边界尚未实现")
        return api

    def test_inputs_cannot_escape_project(self):
        io = self.need_api()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("../private.csv", "..\\\\private.csv", "C:/private.csv", "/private.csv"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    io.resolve_input(root, name)

    def test_atomic_json_roundtrip_keeps_unicode(self):
        io = self.need_api()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "含空格 论文" / "状态.json"
            io.write_json(path, {"标题": "论文", "figures": []})
            self.assertEqual(io.read_json(path), {"标题": "论文", "figures": []})
            self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_svg_exports_real_pdf_png_at_physical_size(self):
        io = self.need_api()
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            svg = root / "source.svg"
            svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="20mm" height="10mm" viewBox="0 0 20 10"><rect width="20" height="10" fill="white"/><circle cx="10" cy="5" r="3" fill="#2563eb"/></svg>', encoding="utf-8")
            result = io.export_svg(svg, root / "exports", 20, 300)
            self.assertTrue(Path(result["pdf"]).read_bytes().startswith(b"%PDF"))
            with Image.open(result["png"]) as image:
                self.assertAlmostEqual(image.width, 20 / 25.4 * 300, delta=1)
                self.assertAlmostEqual(image.height, 10 / 25.4 * 300, delta=1)
            self.assertEqual(io.file_hash(svg), io.file_hash(Path(result["svg"])))

    def test_unknown_checks_remain_unverified(self):
        io = self.need_api()
        result = io.artifact_result("diagram", Path("."), {}, {}, [])
        self.assertEqual(result["checks"], [])
        self.assertNotIn("PASS", json.dumps(result))


if __name__ == "__main__":
    unittest.main()

